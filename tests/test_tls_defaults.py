"""Declarative TLS policy, wheel OpenSSL floor, and connection crypto telemetry tests.

cryptography 45.0.1 is the first release whose wheels are built with OpenSSL
3.5.0. From that release on, the default client group list predicts an
X25519MLKEM768 key share. GHSA-r6ph-v2qm-q3c2 (CVE-2026-26007) affects every
release through 46.0.4 and is fixed in 46.0.5. Platforms that still have
wheels for 46.0.5 or newer are allowed to install those releases. PyPy 3.10
has no such wheel, so that platform keeps the 45.0.7 ceiling.

For outbound HTTPS connections, Hyperbrowser and AsyncHyperbrowser apply a
declarative TLS policy (defaulting to ``{"v1.2": "*", "v1.3": "*"}`` with
``HYPERBROWSER_TLS_POLICY`` env fallback) and support opt-in ``tls_handshake``
telemetry via ``log_tls`` / ``HYPERBROWSER_LOG_TLS=1`` / ``on_tls_handshake``.
"""

import asyncio
import datetime
import ipaddress
import json
import logging
import os
import re
import socket
import ssl
import tempfile
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cryptography
import pytest
from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.backends.openssl.backend import backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID
from packaging.markers import Marker
from packaging.specifiers import SpecifierSet

from hyperbrowser import (
    CLOUDFLARE_TLS12_CIPHERS,
    AsyncHyperbrowser,
    ClientConfig,
    Hyperbrowser,
    HyperbrowserError,
    build_ssl_context,
    parse_tls_policy,
)
from hyperbrowser.tls import (
    TLS_LOGGER_NAME,
    _oid_display_name,
    _oid_indicates_mtc,
    apply_tls_policy,
    extract_tls_handshake_event,
    inspect_peer_certificate_der,
)
from hyperbrowser.transport.async_transport import AsyncTransport
from hyperbrowser.transport.sync import SyncTransport

# IANA TLS Supported Groups identifiers.
X25519MLKEM768 = 0x11EC
SECP256R1 = 0x0017
SECP384R1 = 0x0018
X25519_GROUP = 0x001D

# OpenSSL marks a default client key share with "*".
X25519MLKEM768_KEY_SHARE = b"?*X25519MLKEM768"
OPENSSL_35 = (3, 5, 0)
_PROXY_ENV = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
)

ROOT = Path(__file__).resolve().parents[1]


def _sync_request(url, tls_policy=None):
    transport = SyncTransport("test-key", tls_policy=tls_policy)
    try:
        transport.client.get(url, timeout=2)
    except Exception:
        return
    finally:
        transport.close()


def _async_request(url, tls_policy=None):
    async def run():
        transport = AsyncTransport("test-key", tls_policy=tls_policy)
        try:
            await transport.client.get(url, timeout=2)
        except Exception:
            return
        finally:
            await transport.close()

    asyncio.run(run())


def test_cryptography_floor_starts_at_openssl_35_wheels():
    constraints = _cryptography_constraints()
    # No range drops below the OpenSSL 3.5 floor. PyPy 3.12 starts at
    # 51.0.0, the first release with those wheels, which is still above it.
    for _marker, spec in constraints:
        assert not _specifier_allows(spec, (45, 0, 0)), spec
        assert not _specifier_allows(spec, (41, 0, 0)), spec
        assert _specifier_allows(spec, (45, 0, 1)) or _specifier_allows(
            spec, (51, 0, 1)
        ), spec

    # platform_machine on Windows is the CPU, so 32-bit CPython on an AMD64
    # host looks like AMD64. Markers cannot read sys.maxsize.
    cases = (
        ("PyPy", "3.10", "linux", "x86_64", ((45, 0, 7),), ((46, 0, 5),)),
        ("PyPy", "3.11", "linux", "x86_64", ((46, 0, 5), (50, 0, 2)), ((51, 0, 1),)),
        ("PyPy", "3.12", "linux", "x86_64", ((51, 0, 1),), ((47, 0, 0), (50, 0, 2))),
        ("PyPy", "3.13", "linux", "aarch64", ((51, 0, 1),), ((47, 0, 0),)),
        (
            "CPython",
            "3.12",
            "darwin",
            "x86_64",
            ((46, 0, 5), (48, 0, 1)),
            ((49, 0, 0),),
        ),
        (
            "CPython",
            "3.12",
            "win32",
            "AMD64",
            ((46, 0, 5), (48, 0, 1)),
            ((49, 0, 0), (51, 0, 1)),
        ),
        (
            "CPython",
            "3.12",
            "win32",
            "x86",
            ((48, 0, 1),),
            ((49, 0, 0),),
        ),
        (
            "CPython",
            "3.12",
            "linux",
            "x86_64",
            ((46, 0, 5), (50, 0, 2), (51, 0, 1)),
            (),
        ),
    )
    for implementation, python_version, sys_platform, machine, allows, rejects in cases:
        spec = _matching_cryptography_spec(
            constraints, implementation, python_version, sys_platform, machine
        )
        for version in allows:
            assert _specifier_allows(spec, version), (sys_platform, machine, version)
        for version in rejects:
            assert not _specifier_allows(spec, version), (
                sys_platform,
                machine,
                version,
            )


def test_lock_keeps_pypy312_and_python315_on_published_wheels():
    # Poetry can merge a broad range with the Python 3.8 solution. These
    # are the environments that merge got wrong.
    cases = (
        ("cryptography", "PyPy", "3.10", "linux", "x86_64", "45.0.7"),
        ("cryptography", "PyPy", "3.11", "linux", "x86_64", "50.0.2"),
        ("cryptography", "PyPy", "3.12", "linux", "x86_64", "51.0.1"),
        ("cryptography", "CPython", "3.15", "win32", "AMD64", "48.0.1"),
        ("cryptography", "CPython", "3.15", "darwin", "x86_64", "48.0.1"),
        ("cffi", "CPython", "3.9", "win32", "AMD64", "2.0.0"),
        ("cffi", "CPython", "3.15", "win32", "AMD64", "2.1.1"),
        ("cffi", "CPython", "3.15", "darwin", "x86_64", "2.1.1"),
        ("cffi", "CPython", "3.15", "linux", "x86_64", "2.1.1"),
    )
    for (
        package,
        implementation,
        python_version,
        sys_platform,
        machine,
        expected,
    ) in cases:
        selected = _locked_versions(
            package, implementation, python_version, sys_platform, machine
        )
        assert selected == [expected], (
            package,
            implementation,
            python_version,
            sys_platform,
            machine,
            selected,
        )


def test_installed_cryptography_predicts_x25519mlkem768_keyshare():
    version = _openssl_version(backend.openssl_version_text())
    assert version >= OPENSSL_35, backend.openssl_version_text()

    package = Path(cryptography.__file__).resolve().parent
    images = [
        path.read_bytes()
        for pattern in ("*.so", "*.pyd")
        for path in package.rglob(pattern)
    ]
    assert images
    assert any(X25519MLKEM768_KEY_SHARE in image for image in images)


@pytest.mark.parametrize("request_https", (_sync_request, _async_request))
def test_sdk_https_client_offers_x25519mlkem768_by_default(request_https):
    groups, shares = _client_hello_groups(request_https)
    assert groups

    if ssl.OPENSSL_VERSION_INFO < OPENSSL_35:
        pytest.skip(
            "interpreter {} predates the OpenSSL 3.5 X25519MLKEM768 default".format(
                ssl.OPENSSL_VERSION
            )
        )

    assert groups[0] == X25519MLKEM768
    assert X25519MLKEM768 in shares


# ---------------------------------------------------------------------------
# Declarative TLS policy validation & SSLContext construction tests
# ---------------------------------------------------------------------------


def test_default_tls_policy_sets_cloudflare_parity_versions_and_ciphers(monkeypatch):
    monkeypatch.delenv("HYPERBROWSER_TLS_POLICY", raising=False)
    ctx = build_ssl_context()
    assert ctx.minimum_version == ssl.TLSVersion.TLSv1_2
    assert ctx.maximum_version == ssl.TLSVersion.TLSv1_3

    tls12_ciphers = [
        cipher["name"]
        for cipher in ctx.get_ciphers()
        if cipher.get("protocol") != "TLSv1.3"
    ]
    assert tuple(tls12_ciphers) == CLOUDFLARE_TLS12_CIPHERS
    # Verify no static RSA, 3DES, or CBC/SHA-1 suites are enabled.
    for name in tls12_ciphers:
        assert name.startswith("ECDHE-"), name
        assert "GCM" in name or "CHACHA20-POLY1305" in name, name
        assert "3DES" not in name and "CBC" not in name, name


def test_tls_policy_version_aliases_and_env_precedence(monkeypatch):
    monkeypatch.setenv("HYPERBROWSER_TLS_POLICY", '{"TLSv1.3": "*"}')

    env_ctx = build_ssl_context()
    assert env_ctx.minimum_version == ssl.TLSVersion.TLSv1_3
    assert env_ctx.maximum_version == ssl.TLSVersion.TLSv1_3

    # Explicit client argument overrides HYPERBROWSER_TLS_POLICY.
    override_ctx = build_ssl_context('{"1.2": ["*"], "1.3": []}')
    assert override_ctx.minimum_version == ssl.TLSVersion.TLSv1_2
    assert override_ctx.maximum_version == ssl.TLSVersion.TLSv1_2


@pytest.mark.parametrize(
    "invalid_policy",
    [
        {},
        {"v1.2": [], "v1.3": None},
        {"v1.3": []},
        "",
        "{malformed-json",
        '["v1.3"]',
        {"v1.0": "*"},
        {"v1.1": "*"},
        {"v1.3": "*", "TLSv1.3": "*"},
        {"v1.2": 123},
        {"v1.3": True},
        {"v1.3": ["*", "X25519"]},
        {"v1.3": ["UNKNOWN_GROUP"]},
        {"v1.2": ["UNKNOWN_CIPHER"]},
        {"v1.2": ["ALL"]},
        {"v1.2": ["X25519MLKEM768"]},
        {"v1.2": ["TLS_AES_128_GCM_SHA256"]},
        {"v1.3": ["ECDHE-RSA-AES128-GCM-SHA256"]},
        {"v1.2": "*", "v1.3": ["X25519MLKEM768"]},
        {"v1.2": ["ECDHE-ECDSA-AES128-GCM-SHA256"], "v1.3": ["X25519MLKEM768"]},
        {"v1.2": ["X25519"], "v1.3": ["P-256"]},
        {"v1.2": "*", "v1.3": ["P-256"]},
        {"v1.2": ["P-256"], "v1.3": "*"},
        {"v1.2": ["P-256", "X25519"], "v1.3": ["X25519", "P-256"]},
    ],
)
def test_invalid_tls_policy_rejected_across_sync_and_async_clients(invalid_policy):
    with pytest.raises(ValueError):
        parse_tls_policy(invalid_policy)

    with pytest.raises(ValueError):
        Hyperbrowser(api_key="test-key", tls_policy=invalid_policy)

    with pytest.raises(ValueError):
        AsyncHyperbrowser(api_key="test-key", tls_policy=invalid_policy)


def test_explicit_pqc_group_policy_strictly_enforced_or_raises():
    probe = ssl.create_default_context()
    set_groups_fn = getattr(probe, "set_groups", None)
    runtime_supports_explicit_pqc = False
    if callable(set_groups_fn):
        try:
            set_groups_fn("X25519MLKEM768")
            runtime_supports_explicit_pqc = True
        except (ValueError, ssl.SSLError):
            runtime_supports_explicit_pqc = False

    if runtime_supports_explicit_pqc:
        groups, shares = _client_hello_groups(
            lambda url: _sync_request(url, tls_policy={"v1.3": ["X25519MLKEM768"]})
        )
        assert groups == [X25519MLKEM768]
        assert shares == [X25519MLKEM768]
    else:
        with pytest.raises((ValueError, ssl.SSLError)):
            Hyperbrowser(api_key="test-key", tls_policy={"v1.3": ["X25519MLKEM768"]})
        with pytest.raises((ValueError, ssl.SSLError)):
            AsyncHyperbrowser(
                api_key="test-key", tls_policy={"v1.3": ["X25519MLKEM768"]}
            )


def test_wildcard_pqc_group_preference_and_openssl30_fallback():
    class FakeSSLContext:
        def __init__(self, support_pqc: bool):
            self.support_pqc = support_pqc
            self.minimum_version = None
            self.maximum_version = None
            self.ciphers: Optional[str] = None
            self.groups_tried: List[str] = []
            self.active_groups: Optional[str] = None

        def set_ciphers(self, cipher_list: str) -> None:
            self.ciphers = cipher_list

        def set_groups(self, group_list: str) -> None:
            self.groups_tried.append(group_list)
            if "X25519MLKEM768" in group_list and not self.support_pqc:
                raise ssl.SSLError("unknown group X25519MLKEM768")
            self.active_groups = group_list

    modern_ctx = FakeSSLContext(support_pqc=True)
    apply_tls_policy(modern_ctx, {"v1.2": "*", "v1.3": "*"})  # type: ignore[arg-type]
    assert modern_ctx.active_groups == "X25519MLKEM768:X25519:P-256:P-384"

    legacy_ctx = FakeSSLContext(support_pqc=False)
    apply_tls_policy(legacy_ctx, {"v1.2": "*", "v1.3": "*"})  # type: ignore[arg-type]
    assert legacy_ctx.groups_tried[0] == "X25519MLKEM768:X25519:P-256:P-384"
    assert legacy_ctx.active_groups == "X25519:P-256:P-384"

    strict_ctx = FakeSSLContext(support_pqc=False)
    with pytest.raises(ValueError, match="X25519MLKEM768"):
        apply_tls_policy(strict_ctx, {"v1.3": ["X25519MLKEM768"]})  # type: ignore[arg-type]

    # Cross-version compatible group policies:
    # 1) Cipher-only v1.2 + wildcard v1.3 keeps v1.2 classical curves intact.
    cipher_only_12_ctx = FakeSSLContext(support_pqc=True)
    apply_tls_policy(
        cipher_only_12_ctx,
        {"v1.2": ["ECDHE-ECDSA-AES128-GCM-SHA256"], "v1.3": "*"},
    )  # type: ignore[arg-type]
    assert cipher_only_12_ctx.ciphers == "ECDHE-ECDSA-AES128-GCM-SHA256"
    assert cipher_only_12_ctx.active_groups == "X25519MLKEM768:X25519:P-256:P-384"

    # 2) Matching classical curve across v1.2 and v1.3 with PQC hybrid in v1.3.
    aligned_pqc_ctx = FakeSSLContext(support_pqc=True)
    apply_tls_policy(
        aligned_pqc_ctx,
        {"v1.2": ["P-256"], "v1.3": ["X25519MLKEM768", "P-256"]},
    )  # type: ignore[arg-type]
    assert aligned_pqc_ctx.active_groups == "X25519MLKEM768:P-256"

    # Fails closed when explicit PQC group cannot be honored by the runtime.
    aligned_pqc_legacy = FakeSSLContext(support_pqc=False)
    with pytest.raises(ValueError, match="X25519MLKEM768"):
        apply_tls_policy(
            aligned_pqc_legacy,
            {"v1.2": ["P-256"], "v1.3": ["X25519MLKEM768", "P-256"]},
        )  # type: ignore[arg-type]

    # 3) Explicit curves on v1.2 + cipher-only array on v1.3:
    #    v1.3 constrains ciphers only and adopts v1.2's classical curves with
    #    default hybrid X25519MLKEM768 ahead on OpenSSL 3.5+, falling back to
    #    v1.2's explicit classical curves on OpenSSL 3.0.
    v13_cipher_only_modern = FakeSSLContext(support_pqc=True)
    apply_tls_policy(
        v13_cipher_only_modern,
        {"v1.2": ["P-256"], "v1.3": ["TLS_AES_256_GCM_SHA384"]},
    )  # type: ignore[arg-type]
    assert v13_cipher_only_modern.active_groups == "X25519MLKEM768:P-256"

    v13_cipher_only_legacy = FakeSSLContext(support_pqc=False)
    apply_tls_policy(
        v13_cipher_only_legacy,
        {"v1.2": ["P-256"], "v1.3": ["TLS_AES_256_GCM_SHA384"]},
    )  # type: ignore[arg-type]
    assert v13_cipher_only_legacy.active_groups == "P-256"

    # 4) Cipher-only array on v1.2 + explicit PQC + classical curves on v1.3:
    #    v1.2 constrains TLS 1.2 ciphers only and adopts v1.3's classical curves,
    #    while failing closed if v1.3 is PQC-only with zero classical curves.
    v12_cipher_only_with_explicit_v13 = FakeSSLContext(support_pqc=True)
    apply_tls_policy(
        v12_cipher_only_with_explicit_v13,
        {
            "v1.2": ["ECDHE-ECDSA-AES128-GCM-SHA256"],
            "v1.3": ["X25519MLKEM768", "P-256"],
        },
    )  # type: ignore[arg-type]
    assert v12_cipher_only_with_explicit_v13.ciphers == "ECDHE-ECDSA-AES128-GCM-SHA256"
    assert v12_cipher_only_with_explicit_v13.active_groups == "X25519MLKEM768:P-256"

    v12_cipher_only_legacy = FakeSSLContext(support_pqc=False)
    with pytest.raises(ValueError, match="X25519MLKEM768"):
        apply_tls_policy(
            v12_cipher_only_legacy,
            {
                "v1.2": ["ECDHE-ECDSA-AES128-GCM-SHA256"],
                "v1.3": ["X25519MLKEM768", "P-256"],
            },
        )  # type: ignore[arg-type]

    # Verify accurate error messages for conflicting curve policies.
    with pytest.raises(ValueError, match=r"v1\.2 '\*' requires classical curves"):
        parse_tls_policy({"v1.2": "*", "v1.3": ["X25519MLKEM768"]})
    with pytest.raises(ValueError, match=r"v1\.3 '\*' uses classical curves"):
        parse_tls_policy({"v1.2": ["P-256"], "v1.3": "*"})
    with pytest.raises(
        ValueError, match=r"TLS 1\.2 ECDHE requires at least one classical curve"
    ):
        parse_tls_policy(
            {"v1.2": ["ECDHE-ECDSA-AES128-GCM-SHA256"], "v1.3": ["X25519MLKEM768"]}
        )


def test_single_curve_ecdh_context_without_set_groups_never_drops_explicit_curves():
    """Simulate Python < 3.13/3.14 SSLContext lacking set_groups()."""

    class SingleCurveOnlySSLContext:
        def __init__(self) -> None:
            self.minimum_version = None
            self.maximum_version = None
            self.ciphers: Optional[str] = None
            self.ecdh_calls: List[str] = []
            self.active_curve: Optional[str] = None

        def set_ciphers(self, cipher_list: str) -> None:
            self.ciphers = cipher_list

        def set_ecdh_curve(self, curve_name: str) -> None:
            self.ecdh_calls.append(curve_name)
            # CPython's set_ecdh_curve accepts only single OpenSSL curve NIDs,
            # rejecting colon-separated lists and ML-KEM hybrid groups.
            if curve_name not in {"X25519", "prime256v1", "secp384r1", "secp521r1"}:
                raise ValueError(f"unknown elliptic curve name {curve_name!r}")
            self.active_curve = curve_name

    # 1) '*' + cipher-only v1.3 has zero explicit curve tokens -> uses default
    #    OpenSSL curve list without dropping curves to a single NID.
    default_combo_ctx = SingleCurveOnlySSLContext()
    apply_tls_policy(
        default_combo_ctx,
        {"v1.2": "*", "v1.3": ["TLS_AES_256_GCM_SHA384"]},
    )  # type: ignore[arg-type]
    assert default_combo_ctx.active_curve is None

    # 2) Single explicit curve + cipher-only v1.3 strips the implicitly
    #    prepended X25519MLKEM768 and cleanly enforces 'prime256v1'.
    single_explicit_ctx = SingleCurveOnlySSLContext()
    apply_tls_policy(
        single_explicit_ctx,
        {"v1.2": ["P-256"], "v1.3": ["TLS_AES_256_GCM_SHA384"]},
    )  # type: ignore[arg-type]
    assert single_explicit_ctx.active_curve == "prime256v1"

    # 3) Multi-curve explicit pin fails closed with ValueError instead of
    #    silently truncating ['P-256', 'P-384'] to 'P-256'.
    for multi_curve_policy in (
        {"v1.2": ["P-256", "P-384"], "v1.3": ["TLS_AES_256_GCM_SHA384"]},
        {"v1.2": ["P-256", "P-384"]},
        {"v1.3": ["X25519", "P-256"]},
    ):
        multi_ctx = SingleCurveOnlySSLContext()
        with pytest.raises(ValueError, match=r"lacks SSLContext\.set_groups\(\)"):
            apply_tls_policy(multi_ctx, multi_curve_policy)  # type: ignore[arg-type]
        assert multi_ctx.active_curve is None


@pytest.mark.parametrize("request_fn", (_sync_request, _async_request))
def test_explicit_classical_curve_policy_restricts_client_hello_groups(request_fn):
    groups, _ = _client_hello_groups(
        lambda url: request_fn(url, tls_policy={"v1.3": ["P-256"]})
    )
    assert groups == [SECP256R1]

    # Explicit v1.2 curve + cipher-only v1.3 also restricts ClientHello groups
    # to P-256 on OpenSSL 3.0 (or X25519MLKEM768 + P-256 on OpenSSL 3.5+ with set_groups).
    groups_combo, _ = _client_hello_groups(
        lambda url: request_fn(
            url, tls_policy={"v1.2": ["P-256"], "v1.3": ["TLS_AES_256_GCM_SHA384"]}
        )
    )
    assert SECP256R1 in groups_combo
    assert set(groups_combo).issubset({X25519MLKEM768, SECP256R1})


# ---------------------------------------------------------------------------
# Local TLS server handshake & telemetry tests (sync + async)
# ---------------------------------------------------------------------------


def _generate_self_signed_cert(
    *,
    key_type: str = "ec",
    extra_extensions: Sequence[Tuple[str, bytes]] = (),
) -> Tuple[str, str, bytes]:
    if key_type == "rsa":
        private_key: Any = rsa.generate_private_key(
            public_exponent=65537, key_size=2048
        )
    else:
        private_key = ec.generate_private_key(ec.SECP256R1())

    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = datetime.datetime.now(datetime.timezone.utc)
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(hours=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                    x509.DNSName("localhost"),
                ]
            ),
            critical=False,
        )
    )
    for oid_str, raw_val in extra_extensions:
        builder = builder.add_extension(
            x509.UnrecognizedExtension(x509.ObjectIdentifier(oid_str), raw_val),
            critical=False,
        )

    cert = builder.sign(private_key, hashes.SHA256())
    pem_cert = cert.public_bytes(serialization.Encoding.PEM)
    der_cert = cert.public_bytes(serialization.Encoding.DER)
    pem_key = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    )

    cert_file = tempfile.NamedTemporaryFile(suffix=".pem", delete=False)
    key_file = tempfile.NamedTemporaryFile(suffix=".key", delete=False)
    try:
        cert_file.write(pem_cert)
        cert_file.close()
        key_file.write(pem_key)
        key_file.close()
    except Exception:
        os.unlink(cert_file.name)
        os.unlink(key_file.name)
        raise
    return cert_file.name, key_file.name, der_cert


class _LocalTLSHTTPServer(HTTPServer):
    allow_reuse_address = True

    def get_request(self):
        newsock, fromaddr = self.socket.accept()
        newsock.settimeout(3)
        wrapped = self.ssl_ctx.wrap_socket(newsock, server_side=True)  # type: ignore[attr-defined]
        return wrapped, fromaddr


@contextmanager
def _local_tls_api_server(
    *,
    key_type: str = "ec",
    min_version: Optional[ssl.TLSVersion] = None,
    max_version: Optional[ssl.TLSVersion] = None,
    ciphers: Optional[str] = None,
    extra_extensions: Sequence[Tuple[str, bytes]] = (),
):
    cert_path, key_path, _ = _generate_self_signed_cert(
        key_type=key_type, extra_extensions=extra_extensions
    )
    negotiated: List[Dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _respond(self, payload: Dict[str, Any]) -> None:
            content_length = int(self.headers.get("Content-Length", "0"))
            if content_length > 0:
                self.rfile.read(content_length)
            if isinstance(self.connection, ssl.SSLSocket):
                cipher_info = self.connection.cipher()
                negotiated.append(
                    {
                        "tls_version": self.connection.version(),
                        "cipher_suite": cipher_info[0] if cipher_info else None,
                    }
                )
            encoded = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_POST(self) -> None:
            self._respond({"jobId": "job_tls_123"})

        def do_GET(self) -> None:
            self._respond({"status": "completed"})

        def log_message(self, format: str, *args: Any) -> None:
            return

    srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv_ctx.load_cert_chain(cert_path, key_path)
    if min_version is not None:
        srv_ctx.minimum_version = min_version
    if max_version is not None:
        srv_ctx.maximum_version = max_version
    if ciphers is not None:
        srv_ctx.set_ciphers(ciphers)

    httpd = _LocalTLSHTTPServer(("127.0.0.1", 0), Handler)
    httpd.ssl_ctx = srv_ctx  # type: ignore[attr-defined]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base_url = f"https://127.0.0.1:{httpd.server_address[1]}"

    try:
        with _without_proxy_env():
            prev_cert_file = os.environ.get("SSL_CERT_FILE")
            os.environ["SSL_CERT_FILE"] = cert_path
            try:
                yield base_url, negotiated
            finally:
                if prev_cert_file is None:
                    os.environ.pop("SSL_CERT_FILE", None)
                else:
                    os.environ["SSL_CERT_FILE"] = prev_cert_file
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(2)
        os.unlink(cert_path)
        os.unlink(key_path)


def _exercise_client_scrape(
    *,
    is_async: bool,
    base_url: str,
    api_key: str = "hb_secret_key_never_logged",
    tls_policy: Any = None,
    log_tls: Optional[bool] = None,
    on_tls_handshake: Any = None,
    calls: int = 1,
) -> None:
    if not is_async:
        client = Hyperbrowser(
            api_key=api_key,
            base_url=base_url,
            timeout=5,
            tls_policy=tls_policy,
            log_tls=log_tls,
            on_tls_handshake=on_tls_handshake,
        )
        try:
            for _ in range(calls):
                started = client.scrape.start({"url": "https://example.com"})
                assert started.job_id == "job_tls_123"
        finally:
            client.close()
        return

    async def _run() -> None:
        async with AsyncHyperbrowser(
            api_key=api_key,
            base_url=base_url,
            timeout=5,
            tls_policy=tls_policy,
            log_tls=log_tls,
            on_tls_handshake=on_tls_handshake,
        ) as client:
            for _ in range(calls):
                started = await client.scrape.start({"url": "https://example.com"})
                assert started.job_id == "job_tls_123"

    asyncio.run(_run())


@pytest.mark.parametrize("is_async", (False, True))
def test_default_cloudflare_parity_negotiates_tls13_and_falls_back_to_tls12_ecdhe(
    is_async: bool,
):
    with _local_tls_api_server() as (base_url, negotiated):
        _exercise_client_scrape(is_async=is_async, base_url=base_url)
    assert len(negotiated) == 1
    assert negotiated[0]["tls_version"] == "TLSv1.3"
    assert negotiated[0]["cipher_suite"].startswith("TLS_")

    with _local_tls_api_server(
        min_version=ssl.TLSVersion.TLSv1_2,
        max_version=ssl.TLSVersion.TLSv1_2,
    ) as (base_url_12, negotiated_12):
        _exercise_client_scrape(is_async=is_async, base_url=base_url_12)
    assert len(negotiated_12) == 1
    assert negotiated_12[0]["tls_version"] == "TLSv1.2"
    assert negotiated_12[0]["cipher_suite"] in CLOUDFLARE_TLS12_CIPHERS


@pytest.mark.parametrize("is_async", (False, True))
def test_tls13_only_policy_succeeds_on_tls13_and_rejects_tls12_server(is_async: bool):
    with _local_tls_api_server(
        min_version=ssl.TLSVersion.TLSv1_3,
        max_version=ssl.TLSVersion.TLSv1_3,
    ) as (base_url_13, negotiated_13):
        _exercise_client_scrape(
            is_async=is_async,
            base_url=base_url_13,
            tls_policy={"v1.3": "*"},
        )
    assert negotiated_13[0]["tls_version"] == "TLSv1.3"

    with _local_tls_api_server(
        min_version=ssl.TLSVersion.TLSv1_2,
        max_version=ssl.TLSVersion.TLSv1_2,
    ) as (base_url_12, _):
        with pytest.raises(HyperbrowserError):
            _exercise_client_scrape(
                is_async=is_async,
                base_url=base_url_12,
                tls_policy={"v1.3": "*"},
            )


@pytest.mark.parametrize("is_async", (False, True))
def test_tls12_only_policy_negotiates_tls12_and_rejects_tls13_only_server(
    is_async: bool,
):
    with _local_tls_api_server() as (base_url, negotiated):
        _exercise_client_scrape(
            is_async=is_async,
            base_url=base_url,
            tls_policy={"v1.2": "*"},
        )
    assert negotiated[0]["tls_version"] == "TLSv1.2"
    assert negotiated[0]["cipher_suite"] in CLOUDFLARE_TLS12_CIPHERS

    with _local_tls_api_server(
        min_version=ssl.TLSVersion.TLSv1_3,
        max_version=ssl.TLSVersion.TLSv1_3,
    ) as (base_url_13, _):
        with pytest.raises(HyperbrowserError):
            _exercise_client_scrape(
                is_async=is_async,
                base_url=base_url_13,
                tls_policy={"v1.2": "*"},
            )


@pytest.mark.parametrize("is_async", (False, True))
@pytest.mark.parametrize("policy", (None, {"v1.2": "*"}))
def test_cloudflare_parity_rejects_static_rsa_tls12_server(is_async: bool, policy: Any):
    with _local_tls_api_server(
        key_type="rsa",
        min_version=ssl.TLSVersion.TLSv1_2,
        max_version=ssl.TLSVersion.TLSv1_2,
        ciphers="AES128-GCM-SHA256:AES256-GCM-SHA384:AES128-SHA",
    ) as (base_url, negotiated):
        with pytest.raises(HyperbrowserError):
            _exercise_client_scrape(
                is_async=is_async,
                base_url=base_url,
                tls_policy=policy,
            )
    assert negotiated == []


@pytest.mark.parametrize("is_async", (False, True))
def test_explicit_tls12_cipher_and_curve_policy_enforced(is_async: bool):
    explicit_policy = {
        "v1.2": ["TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256", "P-256"],
        "v1.3": [],
    }
    with _local_tls_api_server(key_type="ec") as (base_url, negotiated):
        _exercise_client_scrape(
            is_async=is_async,
            base_url=base_url,
            tls_policy=explicit_policy,
        )
    assert negotiated == [
        {
            "tls_version": "TLSv1.2",
            "cipher_suite": "ECDHE-ECDSA-AES128-GCM-SHA256",
        }
    ]

    # ECDSA-only TLS 1.2 cipher policy rejects an RSA-cert TLS 1.2 server.
    with _local_tls_api_server(
        key_type="rsa",
        min_version=ssl.TLSVersion.TLSv1_2,
        max_version=ssl.TLSVersion.TLSv1_2,
    ) as (rsa_url, _):
        with pytest.raises(HyperbrowserError):
            _exercise_client_scrape(
                is_async=is_async,
                base_url=rsa_url,
                tls_policy=explicit_policy,
            )


@pytest.mark.parametrize("is_async", (False, True))
def test_tls_handshake_telemetry_quiet_by_default_and_deduplicates_pooled_connections(
    is_async: bool,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.delenv("HYPERBROWSER_LOG_TLS", raising=False)
    secret_key = "hb_live_top_secret_token_value"

    # 1. Default client is completely quiet on hyperbrowser.tls and stdout/stderr.
    with caplog.at_level(logging.INFO, logger=TLS_LOGGER_NAME):
        with _local_tls_api_server() as (base_url, _):
            _exercise_client_scrape(
                is_async=is_async,
                base_url=base_url,
                api_key=secret_key,
                calls=2,
            )
    assert [r for r in caplog.records if r.name == TLS_LOGGER_NAME] == []
    captured_io = capsys.readouterr()
    assert captured_io.out == ""
    assert captured_io.err == ""

    # 2. Opt-in via HYPERBROWSER_LOG_TLS=1 + on_tls_handshake logs once per pooled
    # TLS connection and never leaks API keys/tokens.
    events: List[Dict[str, Any]] = []
    monkeypatch.setenv("HYPERBROWSER_LOG_TLS", "1")
    caplog.clear()

    with _local_tls_api_server() as (base_url, _):
        _exercise_client_scrape(
            is_async=is_async,
            base_url=base_url,
            api_key=secret_key,
            on_tls_handshake=events.append,
            calls=2,
        )

    assert len(events) == 1
    handshake = events[0]
    assert handshake["event"] == "tls_handshake"
    assert handshake["component"] == "python-sdk"
    assert handshake["host"] == "127.0.0.1"
    assert isinstance(handshake["port"], int)
    assert handshake["tls_version"] == "TLSv1.3"
    assert handshake["cipher_suite"].startswith("TLS_")
    assert handshake["key_exchange"] is None or isinstance(
        handshake["key_exchange"], str
    )
    assert isinstance(handshake["is_pqc"], bool)
    assert handshake["cert_sig_alg"] == "ecdsa-with-SHA256"
    assert handshake["cert_key_alg"] == "id-ecPublicKey"
    assert handshake["mtc_indicated"] is False

    tls_records = [r for r in caplog.records if r.name == TLS_LOGGER_NAME]
    assert len(tls_records) == 1
    logged_json = json.loads(tls_records[0].getMessage())
    assert logged_json == handshake
    assert secret_key not in tls_records[0].getMessage()
    assert secret_key not in repr(tls_records[0].__dict__)


@pytest.mark.parametrize("is_async", (False, True))
def test_tls_handshake_telemetry_detects_merkle_tree_certificate_extensions(
    is_async: bool,
    caplog: pytest.LogCaptureFixture,
):
    events: List[Dict[str, Any]] = []

    async def async_callback(event: Dict[str, Any]) -> None:
        events.append(event)

    callback: Any = async_callback if is_async else events.append
    caplog.clear()
    with _local_tls_api_server(
        extra_extensions=(("1.3.6.1.4.1.44363.47.1", b"\x04\x02\x00\x01"),)
    ) as (base_url, _):
        _exercise_client_scrape(
            is_async=is_async,
            base_url=base_url,
            log_tls=True,
            on_tls_handshake=callback,
        )

    assert len(events) == 1
    assert events[0]["mtc_indicated"] is True
    tls_records = [r for r in caplog.records if r.name == TLS_LOGGER_NAME]
    assert len(tls_records) == 1
    assert json.loads(tls_records[0].getMessage())["mtc_indicated"] is True


@pytest.mark.parametrize("is_async", (False, True))
def test_on_tls_handshake_callback_exceptions_never_break_requests(is_async: bool):
    calls: List[str] = []

    def bad_sync_callback(event: Dict[str, Any]) -> None:
        calls.append(event["event"])
        raise RuntimeError("sync telemetry failure")

    async def bad_async_callback(event: Dict[str, Any]) -> None:
        calls.append(event["event"])
        raise RuntimeError("async telemetry failure")

    with _local_tls_api_server() as (base_url, _):
        _exercise_client_scrape(
            is_async=is_async,
            base_url=base_url,
            on_tls_handshake=bad_async_callback if is_async else bad_sync_callback,
        )
        if is_async:
            # Also verify an async client survives a synchronously-throwing callback.
            _exercise_client_scrape(
                is_async=True,
                base_url=base_url,
                on_tls_handshake=bad_sync_callback,
            )

    assert calls == (
        ["tls_handshake", "tls_handshake"] if is_async else ["tls_handshake"]
    )


@pytest.mark.parametrize("is_async", (False, True))
def test_cross_version_compatible_group_and_cipher_policies_handshake(is_async: bool):
    # Cipher-only v1.2 + "*" v1.3 negotiates TLS 1.3 and falls back to TLS 1.2 ECDHE.
    policy = {"v1.2": ["ECDHE-ECDSA-AES128-GCM-SHA256"], "v1.3": "*"}
    with _local_tls_api_server() as (base_url_13, negotiated_13):
        _exercise_client_scrape(
            is_async=is_async, base_url=base_url_13, tls_policy=policy
        )
    assert negotiated_13[0]["tls_version"] == "TLSv1.3"

    with _local_tls_api_server(
        min_version=ssl.TLSVersion.TLSv1_2,
        max_version=ssl.TLSVersion.TLSv1_2,
    ) as (base_url_12, negotiated_12):
        _exercise_client_scrape(
            is_async=is_async, base_url=base_url_12, tls_policy=policy
        )
    assert negotiated_12 == [
        {
            "tls_version": "TLSv1.2",
            "cipher_suite": "ECDHE-ECDSA-AES128-GCM-SHA256",
        }
    ]

    # Matching explicit classical curve across both v1.2 and v1.3.
    aligned_curve_policy = {"v1.2": ["P-256"], "v1.3": ["P-256"]}
    with _local_tls_api_server() as (base_url_aligned, negotiated_aligned):
        _exercise_client_scrape(
            is_async=is_async,
            base_url=base_url_aligned,
            tls_policy=aligned_curve_policy,
        )
    assert negotiated_aligned[0]["tls_version"] == "TLSv1.3"

    # Explicit v1.2 curve + cipher-only v1.3 array negotiates cleanly.
    v12_curve_v13_cipher = {"v1.2": ["P-256"], "v1.3": ["TLS_AES_256_GCM_SHA384"]}
    with _local_tls_api_server() as (base_url_combo1, negotiated_combo1):
        _exercise_client_scrape(
            is_async=is_async,
            base_url=base_url_combo1,
            tls_policy=v12_curve_v13_cipher,
        )
    assert negotiated_combo1[0]["tls_version"] == "TLSv1.3"

    # Cipher-only v1.2 array + explicit v1.3 classical curve negotiates both TLS 1.3 and 1.2.
    v12_cipher_v13_curve = {
        "v1.2": ["ECDHE-ECDSA-AES128-GCM-SHA256"],
        "v1.3": ["P-256"],
    }
    with _local_tls_api_server(
        min_version=ssl.TLSVersion.TLSv1_2,
        max_version=ssl.TLSVersion.TLSv1_2,
    ) as (base_url_combo2, negotiated_combo2):
        _exercise_client_scrape(
            is_async=is_async,
            base_url=base_url_combo2,
            tls_policy=v12_cipher_v13_curve,
        )
    assert negotiated_combo2 == [
        {
            "tls_version": "TLSv1.2",
            "cipher_suite": "ECDHE-ECDSA-AES128-GCM-SHA256",
        }
    ]


def test_certificate_and_group_helpers_separate_mldsa_from_mtc():
    # Verify PQC and classical group extraction when SSLObject.group() is exposed.
    class FakePQCObject:
        def version(self) -> str:
            return "TLSv1.3"

        def cipher(self) -> Tuple[str, str, int]:
            return ("TLS_AES_256_GCM_SHA384", "TLSv1.3", 256)

        def group(self) -> str:
            return "X25519MLKEM768"

        def getpeercert(self, binary_form: bool = False) -> Optional[bytes]:
            return None

    pqc_event = extract_tls_handshake_event(
        FakePQCObject(), host="api.hyperbrowser.ai", port=443
    )
    assert pqc_event["key_exchange"] == "X25519MLKEM768"
    assert pqc_event["is_pqc"] is True
    assert pqc_event["mtc_indicated"] is False

    # Verify ClientConfig passthrough.
    cfg = ClientConfig(
        api_key="test-key",
        tls_policy={"v1.3": "*"},
        log_tls=False,
    )
    client = Hyperbrowser(config=cfg)
    try:
        assert client.transport.ssl_context.minimum_version == ssl.TLSVersion.TLSv1_3
    finally:
        client.close()

    # Verify id-alg-unsigned (RFC 9688 signatureless X.509 / MTC) and MTC arcs
    # indicate MTC, whereas ML-DSA-44/65/87 OIDs alone do not.
    assert _oid_indicates_mtc("1.3.6.1.5.5.7.6.36") is True
    assert (
        _oid_display_name(x509.ObjectIdentifier("1.3.6.1.5.5.7.6.36"))
        == "id-alg-unsigned"
    )
    assert _oid_indicates_mtc("1.3.6.1.5.5.7.1.36") is True
    assert _oid_indicates_mtc("1.3.6.1.4.1.44363.47.1") is True
    for mldsa_oid, mldsa_name in (
        ("2.16.840.1.101.3.4.3.17", "ML-DSA-44"),
        ("2.16.840.1.101.3.4.3.18", "ML-DSA-65"),
        ("2.16.840.1.101.3.4.3.19", "ML-DSA-87"),
    ):
        assert _oid_indicates_mtc(mldsa_oid) is False
        assert _oid_display_name(x509.ObjectIdentifier(mldsa_oid)) == mldsa_name

    # Verify PKIX MTC proof extension OID sets mtc_indicated=True, and
    # id-alg-unsigned signature OID sets mtc_indicated=True on all runtimes.
    cert_path, key_path, pkix_mtc_der = _generate_self_signed_cert(
        extra_extensions=(("1.3.6.1.5.5.7.1.36", b"\x04\x02\x01\x02"),)
    )
    os.unlink(cert_path)
    os.unlink(key_path)
    _, _, pkix_mtc_flag = inspect_peer_certificate_der(pkix_mtc_der)
    assert pkix_mtc_flag is True

    ec_cert_path, ec_key_path, ec_der = _generate_self_signed_cert()
    os.unlink(ec_cert_path)
    os.unlink(ec_key_path)
    unsigned_der = ec_der.replace(
        bytes.fromhex(
            "06082a8648ce3d040302"
        ),  # ecdsa-with-SHA256 (1.2.840.10045.4.3.2)
        bytes.fromhex("06082b06010505070624"),  # id-alg-unsigned (1.3.6.1.5.5.7.6.36)
    )
    assert inspect_peer_certificate_der(unsigned_der) == (
        "id-alg-unsigned",
        "id-ecPublicKey",
        True,
    )

    # Verify standard X.509 ML-DSA-65 certificate reports ML-DSA-65 in
    # cert_sig_alg/cert_key_alg while keeping mtc_indicated=False on backends
    # with ML-DSA keygen support (cryptography 47 on Python 3.8 raises
    # UnsupportedAlgorithm).
    try:
        from cryptography.hazmat.primitives.asymmetric import mldsa

        mldsa_key = mldsa.MLDSA65PrivateKey.generate()
    except (ImportError, UnsupportedAlgorithm):
        return
    subject = issuer = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "pqc.hyperbrowser.ai")]
    )
    now = datetime.datetime.now(datetime.timezone.utc)
    mldsa_cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(mldsa_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(hours=1))
        .sign(mldsa_key, None)
    )
    sig_alg, key_alg, mtc_flag = inspect_peer_certificate_der(
        mldsa_cert.public_bytes(serialization.Encoding.DER)
    )
    assert sig_alg == "ML-DSA-65"
    assert key_alg == "ML-DSA-65"
    assert mtc_flag is False

    # Adding an MTC extension to an ML-DSA cert flips mtc_indicated=True.
    mldsa_mtc_cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(mldsa_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(hours=1))
        .add_extension(
            x509.UnrecognizedExtension(
                x509.ObjectIdentifier("1.3.6.1.4.1.44363.47.1"), b"\x04\x00"
            ),
            critical=False,
        )
        .sign(mldsa_key, None)
    )
    sig_alg_mtc, key_alg_mtc, mtc_flag_with_ext = inspect_peer_certificate_der(
        mldsa_mtc_cert.public_bytes(serialization.Encoding.DER)
    )
    assert sig_alg_mtc == "ML-DSA-65"
    assert key_alg_mtc == "ML-DSA-65"
    assert mtc_flag_with_ext is True


# ---------------------------------------------------------------------------
# ClientHello wire parser & pyproject / poetry.lock helpers
# ---------------------------------------------------------------------------


def _client_hello_groups(request_https):
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    url = "https://127.0.0.1:{}/".format(server.getsockname()[1])
    # httpx trusts HTTPS_PROXY and ALL_PROXY. Clear them before either
    # transport is constructed so the handshake reaches this listener.
    with _without_proxy_env():
        thread = threading.Thread(target=request_https, args=(url,))
        thread.start()
        server.settimeout(5)
        try:
            connection, _ = server.accept()
            connection.settimeout(5)
            try:
                record = _read_tls_record(connection)
            finally:
                connection.close()
        finally:
            server.close()
            thread.join(5)

    return _parse_client_hello(record)


@contextmanager
def _without_proxy_env():
    saved = {name: os.environ.get(name) for name in _PROXY_ENV}
    try:
        for name in _PROXY_ENV:
            os.environ.pop(name, None)
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def _read_tls_record(connection):
    record = b""
    while True:
        if len(record) >= 5:
            needed = 5 + int.from_bytes(record[3:5], "big")
            if len(record) >= needed:
                return record[:needed]
        chunk = connection.recv(16384)
        assert chunk, "TLS client closed before sending a ClientHello"
        record += chunk


def _parse_client_hello(record):
    assert record[0] == 22, "expected a TLS handshake record"
    handshake = record[5:]
    assert handshake[0] == 1, "expected a ClientHello"
    hello_length = int.from_bytes(handshake[1:4], "big")
    hello = handshake[4 : 4 + hello_length]
    # legacy_version (2) + random (32)
    index = 34
    session_id_length = hello[index]
    index += 1 + session_id_length
    cipher_suites_length = int.from_bytes(hello[index : index + 2], "big")
    index += 2 + cipher_suites_length
    compression_length = hello[index]
    index += 1 + compression_length
    extensions_length = int.from_bytes(hello[index : index + 2], "big")
    index += 2
    end = index + extensions_length

    groups = []
    shares = []
    while index + 4 <= end:
        extension_type = int.from_bytes(hello[index : index + 2], "big")
        extension_length = int.from_bytes(hello[index + 2 : index + 4], "big")
        payload = hello[index + 4 : index + 4 + extension_length]
        index += 4 + extension_length
        if extension_type == 10:
            groups = _u16_list(payload)
        elif extension_type == 51:
            shares = _key_share_groups(payload)
    return groups, shares


def _u16_list(payload):
    listed = int.from_bytes(payload[:2], "big")
    body = payload[2 : 2 + listed]
    return [
        int.from_bytes(body[offset : offset + 2], "big")
        for offset in range(0, len(body), 2)
    ]


def _key_share_groups(payload):
    listed = int.from_bytes(payload[:2], "big")
    body = payload[2 : 2 + listed]
    groups = []
    offset = 0
    while offset + 4 <= len(body):
        groups.append(int.from_bytes(body[offset : offset + 2], "big"))
        key_length = int.from_bytes(body[offset + 2 : offset + 4], "big")
        offset += 4 + key_length
    return groups


def _openssl_version(text):
    assert text.startswith("OpenSSL "), text
    numbers = text.split()[1].split(".")
    assert len(numbers) >= 3, text
    return tuple(int(part) for part in numbers[:3])


def _matching_cryptography_spec(
    constraints, implementation, python_version, sys_platform, machine
):
    environment = {
        "implementation_name": implementation.lower(),
        "implementation_version": "0",
        "os_name": "nt" if sys_platform == "win32" else "posix",
        "platform_machine": machine,
        "platform_release": "",
        "platform_system": "",
        "platform_version": "",
        "python_full_version": python_version + ".0",
        "platform_python_implementation": implementation,
        "python_version": python_version,
        "sys_platform": sys_platform,
    }
    matches = [
        spec for marker, spec in constraints if Marker(marker).evaluate(environment)
    ]
    assert len(matches) == 1, (implementation, python_version, sys_platform, machine)
    return matches[0]


def _locked_versions(package, implementation, python_version, sys_platform, machine):
    environment = {
        "implementation_name": implementation.lower(),
        "implementation_version": "0",
        "os_name": "nt" if sys_platform == "win32" else "posix",
        "platform_machine": machine,
        "platform_release": "",
        "platform_system": "",
        "platform_version": "",
        "python_full_version": python_version + ".2",
        "platform_python_implementation": implementation,
        "python_version": python_version,
        "sys_platform": sys_platform,
    }
    selected = []
    text = (ROOT / "poetry.lock").read_text(encoding="utf-8")
    for chunk in text.split("[[package]]"):
        name = re.search(r'(?m)^name = "([^"]+)"', chunk)
        if name is None or name.group(1) != package:
            continue
        version = re.search(r'(?m)^version = "([^"]+)"', chunk).group(1)
        marker_match = re.search(r'(?m)^markers = "(.*)"$', chunk)
        if marker_match is not None:
            marker = marker_match.group(1).replace('\\"', '"')
            if not Marker(marker).evaluate(environment):
                continue
        python_versions = re.search(r'(?m)^python-versions = "(.*)"$', chunk)
        if python_versions is not None:
            requires = SpecifierSet(python_versions.group(1))
            if not requires.contains(python_version + ".2"):
                continue
        selected.append(version)
    return selected


def _cryptography_constraints():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    single = re.search(r'(?m)^cryptography = "([^"]+)"\s*$', text)
    if single:
        return [("", single.group(1))]
    block = re.search(r"(?ms)^cryptography = \[(.*?)\n\]\s*$", text)
    assert block is not None
    found = re.findall(
        r'version = "([^"]+)", markers = "([^"]*)"',
        block.group(1),
    )
    assert found
    return [(marker, spec) for spec, marker in found]


def _specifier_allows(spec, version):
    for part in spec.split(","):
        part = part.strip()
        if part.startswith(">="):
            if version < _version_tuple(part[2:]):
                return False
        elif part.startswith("<="):
            if version > _version_tuple(part[2:]):
                return False
        elif part.startswith(">"):
            if version <= _version_tuple(part[1:]):
                return False
        elif part.startswith("<"):
            if version >= _version_tuple(part[1:]):
                return False
        elif part.startswith("=="):
            if version != _version_tuple(part[2:]):
                return False
        else:
            raise AssertionError("unsupported specifier {}".format(part))
    return True


def _version_tuple(text):
    return tuple(int(part) for part in text.split("."))
