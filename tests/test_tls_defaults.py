"""Default HTTPS stays on the TLS library's group list.

cryptography 45.0.1 is the first release whose wheels are built with OpenSSL
3.5.0. From that release on, the default client group list predicts an
X25519MLKEM768 key share. The SDK does not install a TLS stack of its own:
httpx uses the interpreter default, which offers the same hybrid when that
OpenSSL is 3.5 or newer.
"""

import asyncio
import re
import socket
import ssl
import threading
from pathlib import Path

import cryptography
import pytest
from cryptography.hazmat.backends.openssl.backend import backend

from hyperbrowser.transport.async_transport import AsyncTransport
from hyperbrowser.transport.sync import SyncTransport

# IANA TLS Supported Groups identifier for X25519MLKEM768.
X25519MLKEM768 = 0x11EC
# OpenSSL marks a default client key share with "*".
X25519MLKEM768_KEY_SHARE = b"?*X25519MLKEM768"
OPENSSL_35 = (3, 5, 0)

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
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(
        r'(?m)^cryptography = ">=([0-9]+(?:\.[0-9]+)*)"\s*$',
        text,
    )
    assert match is not None
    floor = tuple(int(part) for part in match.group(1).split("."))
    # 45.0.1 is the first wheel rebuild with OpenSSL 3.5.0.
    assert floor >= (45, 0, 1)


def test_installed_cryptography_predicts_x25519mlkem768_keyshare():
    version = _openssl_version(backend.openssl_version_text())
    assert version >= OPENSSL_35, backend.openssl_version_text()

    images = [
        path.read_bytes()
        for path in Path(cryptography.__file__).resolve().parent.rglob("*.so")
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
