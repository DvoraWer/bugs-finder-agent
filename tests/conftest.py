"""Loaded by pytest before any test module: trust the Windows certificate store first,
so anthropic/httpx (imported later by the tests) use it."""
import truststore

truststore.inject_into_ssl()
