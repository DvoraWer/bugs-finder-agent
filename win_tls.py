"""Environment workaround (not agent logic): TLS through a TLS-inspecting proxy on Windows.

Python side: every entry point calls truststore.inject_into_ssl(), so Python trusts the
Windows certificate store (which holds the proxy's root).

Bundled Claude Code CLI (SDK variant): it already loads the Windows store by default, so the
proxy's roots are trusted. But some proxies (seen with NetFree) send two versions of their
intermediate, and the first one names an issuer that is in no store. Windows tries the other
path; the CLI does not, and fails with UNABLE_TO_GET_ISSUER_CERT_LOCALLY.

The fix hands the CLI the proxy's *good* intermediates via NODE_EXTRA_CA_CERTS: only CA
certificates whose signature verifies up to a root that Windows trusts for TLS server
authentication, that are currently valid, allowed for serverAuth, allowed to sign certificates,
and not in the Windows Disallowed store. Windows would build the same path itself, so the file
supplies a path and no new trust. Nothing is written when there is no proxy, or off Windows.
"""
from __future__ import annotations

import os
import socket
import ssl
import sys
import tempfile
import warnings
from datetime import datetime, timezone
from pathlib import Path

API_HOST = "api.anthropic.com"
SERVER_AUTH = "1.3.6.1.5.5.7.3.1"        # id-kp-serverAuth
ANY_EKU = "2.5.29.37.0"                  # anyExtendedKeyUsage
BUNDLE = Path(tempfile.gettempdir()) / "project-checker-proxy-intermediates.pem"


def _load(der: bytes):
    from cryptography import x509
    from cryptography.utils import CryptographyDeprecationWarning
    with warnings.catch_warnings():  # a few old store roots have a non-positive serial number
        warnings.simplefilter("ignore", CryptographyDeprecationWarning)
        return x509.load_der_x509_certificate(der)


def _signed_by_any(cert, issuers) -> bool:
    for issuer in issuers:
        try:
            cert.verify_directly_issued_by(issuer)
            return True
        except Exception:  # wrong issuer name, bad signature, unsupported algorithm
            continue
    return False


def _ext(cert, cls):
    from cryptography import x509
    try:
        return cert.extensions.get_extension_for_class(cls).value
    except x509.ExtensionNotFound:
        return None


def _usable_ca(cert, now: datetime) -> bool:
    """A CA cert that may sign TLS server certs right now."""
    from cryptography import x509
    basic = _ext(cert, x509.BasicConstraints)
    if basic is None or not basic.ca:
        return False
    if not (cert.not_valid_before_utc <= now <= cert.not_valid_after_utc):
        return False
    usage = _ext(cert, x509.KeyUsage)
    if usage is not None and not usage.key_cert_sign:
        return False
    eku = _ext(cert, x509.ExtendedKeyUsage)
    if eku is not None and not {o.dotted_string for o in eku} & {SERVER_AUTH, ANY_EKU}:
        return False
    return True


def trusted_roots(entries) -> list[bytes]:
    """From ssl.enum_certificates("ROOT"): the roots Windows trusts for TLS server auth.
    The trust value is True (all purposes) or a set of allowed EKU OIDs."""
    return [der for der, enc, trust in entries
            if enc == "x509_asn" and (trust is True or SERVER_AUTH in trust)]


def good_intermediates(sent_der: list[bytes], root_der: list[bytes],
                       distrusted: list[bytes] = (), now: datetime | None = None) -> list[bytes]:
    """The sent CA certs that chain (signature-verified) to one of the given roots and that
    Windows would accept on a TLS server path (see _usable_ca), minus the distrusted ones."""
    now = now or datetime.now(timezone.utc)
    blocked = set(distrusted)
    trusted = []
    for der in root_der:
        if der in blocked:
            continue
        try:
            trusted.append(_load(der))
        except ValueError:
            continue
    candidates = []
    for der in sent_der:
        if der in blocked:
            continue
        try:
            cert = _load(der)
        except ValueError:
            continue
        if _usable_ca(cert, now):
            candidates.append((der, cert))
    good: list[bytes] = []
    added = True
    while added:  # repeat: an intermediate may be signed by another intermediate we just accepted
        added = False
        for der, cert in candidates:
            if der not in good and _signed_by_any(cert, trusted):
                good.append(der)
                trusted.append(cert)
                added = True
    return good


def _sent_chain(host: str) -> list[bytes]:
    """The certificates the server (or proxy) sends, without the leaf. Inspection only: the
    handshake is not trusted for anything and no HTTP request is sent."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, 443), timeout=10) as sock, ctx.wrap_socket(sock, server_hostname=host) as tls:
        chain = tls.get_unverified_chain() or []  # Python 3.13+
    return [c if isinstance(c, bytes) else c.public_bytes(ssl._ssl.ENCODING_DER) for c in chain[1:]]


def cli_proxy_chain_env(host: str = API_HOST) -> dict[str, str]:
    """Env for the bundled CLI: NODE_EXTRA_CA_CERTS with the proxy's good intermediates (if any).

    A NODE_EXTRA_CA_CERTS file the user already set is kept (its contents come first)."""
    if sys.platform != "win32" or not hasattr(ssl.SSLSocket, "get_unverified_chain"):
        return {}
    try:
        sent = _sent_chain(host)
    except OSError:
        return {}  # offline etc.: let the real request report the error
    roots = trusted_roots(ssl.enum_certificates("ROOT"))
    distrusted = [der for der, enc, _ in ssl.enum_certificates("Disallowed") if enc == "x509_asn"]
    good = good_intermediates(sent, roots, distrusted)
    if not good:
        return {}  # no proxy (public chain), or nothing that chains to a local root
    parts = []
    existing = os.environ.get("NODE_EXTRA_CA_CERTS")
    if existing and Path(existing).is_file():
        parts.append(Path(existing).read_text(encoding="utf-8", errors="replace"))
    parts += [ssl.DER_cert_to_PEM_cert(der) for der in good]
    BUNDLE.write_text("".join(parts), encoding="ascii", errors="ignore")
    return {"NODE_EXTRA_CA_CERTS": str(BUNDLE)}
