"""Network boundaries for releases and user-submitted reports, using in-memory transports."""

import gzip
import json
import zlib

import httpx
import pytest

from kira.ui import releases


def unread_body():
    raise AssertionError("This response body should be closed without reading it")
    yield b""


@pytest.mark.parametrize("encoding", ["identity", "gzip", "deflate"])
def test_asset_download_follows_get_redirects_without_reading_their_bodies(tmp_path, encoding):
    seen = []
    package = b"release data " * 12000
    encoded = {"identity": package, "gzip": gzip.compress(package), "deflate": zlib.compress(package)}[encoding]

    def handle(request):
        seen.append(request)
        if request.url.host == "release.example":
            return httpx.Response(302, headers={"Location": "https://assets.example/file"}, content=unread_body())
        assert request.headers["Accept-Encoding"] == "identity"
        assert "Authorization" not in request.headers
        return httpx.Response(200, headers={"Content-Encoding": encoding}, content=iter((encoded[:8], encoded[8:])))

    target = tmp_path / "package.deb"
    with httpx.Client(transport=httpx.MockTransport(handle), headers={"Authorization": "synthetic"}) as client:
        releases.download(client, "https://release.example/package", len(package), target)
    assert target.read_bytes() == package
    assert [r.method for r in seen] == ["GET", "GET"]


@pytest.mark.parametrize("encoding", ["identity", "gzip"])
def test_release_metadata_and_files_enforce_the_byte_limit_before_eof(tmp_path, monkeypatch, encoding):
    document = json.dumps({"tag_name": "v1.0.0", "notes": ["sample"] * 20}).encode()
    encoded = gzip.compress(document) if encoding == "gzip" else document
    monkeypatch.setattr(releases, "MAX_RELEASE_BYTES", 96)

    def chunks():
        yield encoded[:10]
        yield encoded[10:]
        raise AssertionError("The response already exceeded its limit")

    def handle(_request):
        return httpx.Response(200, headers={"Content-Encoding": encoding}, content=chunks())

    target = tmp_path / "existing.deb"
    target.write_bytes(b"previous")
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(releases.UpdateError):
            releases.latest_release(client)
        with pytest.raises(releases.UpdateError):
            releases.download(client, "https://release.example/package", 96, target)
    assert target.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize("status", [302, 307, 308])
@pytest.mark.parametrize("kind", ["feedback", "diagnostics"])
def test_submissions_stay_on_the_configured_service(kind, status):
    seen = []

    def handle(request):
        seen.append(request)
        return httpx.Response(status, headers={"Location": "https://other.example/receipt"}, content=unread_body())

    with httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=True) as client:
        with pytest.raises(releases.UpdateError):
            if kind == "feedback":
                releases.submit_feedback({"message": "Synthetic report", "installation_id": "sample"}, client=client)
            else:
                releases.submit_diagnostic_report(payload_text="Synthetic report", kind="source",
                                                 installation_id_value="sample", client=client)
    assert len(seen) == 1
    assert seen[0].method == "POST"
    assert seen[0].url.path == f"/v1/{kind}"
