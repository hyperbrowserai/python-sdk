import asyncio
from email import policy
from email.parser import BytesParser
from io import BytesIO

import httpx
import pytest

from hyperbrowser import AsyncHyperbrowser, Hyperbrowser
from hyperbrowser.exceptions import HyperbrowserError


@pytest.mark.parametrize("is_async", [False, True])
def test_upload_multipart_filename_and_contents(monkeypatch, tmp_path, is_async):
    requests = []

    def respond(request):
        assert request.method == "POST"
        assert request.url.path == "/api/session/session-id/uploads"
        multipart = BytesParser(policy=policy.default).parsebytes(
            b"Content-Type: "
            + request.headers["content-type"].encode()
            + b"\r\n\r\n"
            + request.content
        )
        (part,) = multipart.iter_parts()
        assert part.get_param("name", header="content-disposition") == "file"
        filename = part.get_filename()
        requests.append((filename, part.get_payload(decode=True)))
        return httpx.Response(
            200, json={"message": "uploaded", "originalName": filename}
        )

    path = tmp_path / "original.txt"
    path.write_bytes(b"path")
    named = BytesIO(b"stream")
    named.name = "stream.txt"
    unnamed = BytesIO(b"unnamed")
    cases = [
        ((str(path),), "original.txt", b"path"),
        ((str(path), "renamed.txt"), "renamed.txt", b"path"),
        ((named,), "stream.txt", b"stream"),
        ((unnamed, "override.bin"), "override.bin", b"unnamed"),
        ((b"", "empty.bin"), "empty.bin", b""),
        ((b"\x00\xff", "binary.bin"), "binary.bin", b"\x00\xff"),
    ]
    transport = httpx.MockTransport(respond)

    async def exercise_async():
        client = AsyncHyperbrowser(api_key="local-only")
        async with httpx.AsyncClient(transport=transport) as http:
            monkeypatch.setattr(client.transport, "client", http)
            for args, name, _ in cases:
                result = await client.sessions.upload_file("session-id", *args)
                assert result.original_name == name
            for name in (None, ""):
                with pytest.raises(HyperbrowserError, match="file_name is required"):
                    await client.sessions.upload_file(
                        "session-id", b"data", file_name=name
                    )
        await client.close()

    if is_async:
        asyncio.run(exercise_async())
    else:
        client = Hyperbrowser(api_key="local-only")
        with httpx.Client(transport=transport) as http:
            monkeypatch.setattr(client.transport, "client", http)
            for args, name, _ in cases:
                result = client.sessions.upload_file("session-id", *args)
                assert result.original_name == name
            for name in (None, ""):
                with pytest.raises(HyperbrowserError, match="file_name is required"):
                    client.sessions.upload_file("session-id", b"data", file_name=name)
        client.close()
    assert requests == [(name, data) for _, name, data in cases]
    assert not named.closed and not unnamed.closed
