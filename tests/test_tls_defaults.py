"""Default HTTPS stays on the TLS library's group list.

cryptography 45.0.1 is the first release whose wheels are built with OpenSSL
3.5.0. From that release on, the default client group list predicts an
X25519MLKEM768 key share. GHSA-r6ph-v2qm-q3c2 (CVE-2026-26007) affects every
release through 46.0.4 and is fixed in 46.0.5. Platforms that still have
wheels for 46.0.5 or newer are allowed to install those releases. PyPy 3.10
has no such wheel, so that platform keeps the 45.0.7 ceiling. The SDK does
not install a TLS stack of its own: httpx uses the interpreter default,
which offers the same hybrid when that OpenSSL is 3.5 or newer.
"""

import asyncio
import os
import re
import socket
import ssl
import threading
from contextlib import contextmanager
from pathlib import Path

import cryptography
import pytest
from cryptography.hazmat.backends.openssl.backend import backend
from packaging.markers import Marker
from packaging.specifiers import SpecifierSet

from hyperbrowser.transport.async_transport import AsyncTransport
from hyperbrowser.transport.sync import SyncTransport

# IANA TLS Supported Groups identifier for X25519MLKEM768.
X25519MLKEM768 = 0x11EC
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


def _sync_request(url):
    transport = SyncTransport("test-key")
    try:
        transport.client.get(url, timeout=2)
    except Exception:
        return
    finally:
        transport.close()


def _async_request(url):
    async def run():
        transport = AsyncTransport("test-key")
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
