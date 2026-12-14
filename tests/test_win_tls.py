"""Unit tests for the Windows TLS workaround (no network): which proxy intermediates may be
handed to the bundled CLI. Only CA certs that chain, signature-verified, to a trusted root."""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from win_tls import SERVER_AUTH, good_intermediates, trusted_roots  # noqa: E402


def _cert(subject, issuer, key, signer, ca=True, days=(-1, 30), eku=None):
    now = dt.datetime.now(dt.timezone.utc)
    name = lambda cn: x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])  # noqa: E731
    builder = (x509.CertificateBuilder().subject_name(name(subject)).issuer_name(name(issuer))
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now + dt.timedelta(days=days[0]))
               .not_valid_after(now + dt.timedelta(days=days[1]))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
    if eku is not None:
        builder = builder.add_extension(x509.ExtendedKeyUsage(eku), critical=False)
    return builder.sign(signer, hashes.SHA256()).public_bytes(serialization.Encoding.DER)


def _key():
    return ec.generate_private_key(ec.SECP256R1())


def test_keeps_intermediates_that_chain_to_a_trusted_root():
    root_k, mid_k, node_k = _key(), _key(), _key()
    root = _cert("Proxy Root", "Proxy Root", root_k, root_k)
    mid = _cert("Proxy Intermediate", "Proxy Root", mid_k, root_k)
    node = _cert("Proxy Node", "Proxy Intermediate", node_k, mid_k)
    # sent in "wrong" order: node first, so acceptance needs the repeat-until-stable loop
    assert good_intermediates([node, mid], [root]) == [mid, node]


def test_drops_intermediate_whose_issuer_is_in_no_store():
    # The NetFree case: a second version of the node intermediate, issued by a CA we don't have.
    root_k, mid_k, node_k, unknown_k = _key(), _key(), _key(), _key()
    root = _cert("Proxy Root", "Proxy Root", root_k, root_k)
    mid = _cert("Proxy Intermediate", "Proxy Root", mid_k, root_k)
    node_good = _cert("Proxy Node", "Proxy Intermediate", node_k, mid_k)
    node_orphan = _cert("Proxy Node", "Proxy Sign HOT", node_k, unknown_k)
    assert good_intermediates([node_orphan, mid, node_good], [root]) == [mid, node_good]


def test_never_trusts_a_forged_cert_with_a_trusted_issuer_name():
    root_k, attacker_k = _key(), _key()
    root = _cert("Proxy Root", "Proxy Root", root_k, root_k)
    forged = _cert("Evil CA", "Proxy Root", attacker_k, attacker_k)  # right issuer name, wrong key
    assert good_intermediates([forged], [root]) == []


def test_skips_non_ca_certs_and_garbage():
    root_k, leaf_k = _key(), _key()
    root = _cert("Proxy Root", "Proxy Root", root_k, root_k)
    leaf = _cert("api.example.com", "Proxy Root", leaf_k, root_k, ca=False)
    assert good_intermediates([leaf, b"not a certificate"], [root, b"junk"]) == []


def test_public_chain_without_proxy_adds_nothing():
    real_root_k, proxy_root_k, mid_k = _key(), _key(), _key()
    public_root = _cert("Public Root", "Public Root", real_root_k, real_root_k)
    proxy_mid = _cert("Proxy Intermediate", "Proxy Root", mid_k, proxy_root_k)
    assert good_intermediates([proxy_mid], [public_root]) == []


# ---------- review fix #6: add only what Windows itself would trust for TLS servers ----------

def test_trusted_roots_keeps_only_server_auth_roots():
    k1, k2, k3 = _key(), _key(), _key()
    any_use = _cert("Any", "Any", k1, k1)
    tls_ok = _cert("Tls", "Tls", k2, k2)
    mail_only = _cert("Mail", "Mail", k3, k3)
    entries = [(any_use, "x509_asn", True),
               (tls_ok, "x509_asn", frozenset({SERVER_AUTH, "1.3.6.1.5.5.7.3.4"})),
               (mail_only, "x509_asn", frozenset({"1.3.6.1.5.5.7.3.4"})),
               (b"crl", "pkcs_7_asn", True)]
    assert trusted_roots(entries) == [any_use, tls_ok]


def test_drops_expired_or_not_yet_valid_intermediates():
    root_k, mid_k = _key(), _key()
    root = _cert("Proxy Root", "Proxy Root", root_k, root_k)
    expired = _cert("Old Mid", "Proxy Root", mid_k, root_k, days=(-30, -1))
    future = _cert("New Mid", "Proxy Root", mid_k, root_k, days=(1, 30))
    assert good_intermediates([expired, future], [root]) == []


def test_drops_intermediate_whose_eku_excludes_server_auth():
    root_k, mid_k = _key(), _key()
    root = _cert("Proxy Root", "Proxy Root", root_k, root_k)
    client_only = _cert("Mid", "Proxy Root", mid_k, root_k, eku=[ExtendedKeyUsageOID.CLIENT_AUTH])
    server = _cert("Mid2", "Proxy Root", mid_k, root_k, eku=[ExtendedKeyUsageOID.SERVER_AUTH])
    assert good_intermediates([client_only, server], [root]) == [server]


def test_drops_intermediate_listed_in_disallowed_store():
    root_k, mid_k = _key(), _key()
    root = _cert("Proxy Root", "Proxy Root", root_k, root_k)
    mid = _cert("Proxy Intermediate", "Proxy Root", mid_k, root_k)
    assert good_intermediates([mid], [root], distrusted=[mid]) == []
