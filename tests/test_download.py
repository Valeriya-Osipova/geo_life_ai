import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.error import URLError

import pytest

from pipelines import download as dl


DATA = b"small synthetic file"


class Response(io.BytesIO):
    def __init__(self, offset, body):
        super().__init__(body)
        self.status = 206 if offset else 200
        self.headers = {"ETag": '"v1"', "Content-Length": str(len(DATA)-offset),
                        "Accept-Ranges": "bytes",
                        "Content-Range": f"bytes {offset}-{len(DATA)-1}/{len(DATA)}"}


@pytest.fixture
def source(monkeypatch, tmp_path):
    item = dict(source_id="test", url="https://download.geofabrik.de/sample.bin",
                version="1", size_bytes=len(DATA), format="bin", etag="v1",
                provider_md5=hashlib.md5(DATA).hexdigest(), published_at=None,
                coverage=None, license=None)
    calls = []

    def serve(entry, method, offset=0):
        calls.append((method, offset))
        return Response(offset, DATA[offset:])

    monkeypatch.setattr(dl, "request", serve)
    monkeypatch.setattr(dl.time, "sleep", lambda _: None)
    return item, tmp_path, calls


def test_verified_and_repeat(source):
    item, root, calls = source
    result = dl.download(item, root)
    path = Path(result["local_path"])
    assert path.read_bytes() == DATA
    assert result["sha256"] == hashlib.sha256(DATA).hexdigest()
    assert result["verification_status"] == "verified"
    assert result == json.loads(path.with_suffix(".bin.json").read_text())
    assert dl.download(item, root) == result
    assert calls == [("HEAD", 0), ("GET", 0)]


def test_corrupt_local(source):
    item, root, _ = source
    path = Path(dl.download(item, root)["local_path"])
    path.write_bytes(b"x" * len(DATA))
    with pytest.raises(ValueError, match="damaged"):
        dl.download(item, root)
    assert json.loads(path.with_suffix(".bin.json").read_text())["verification_status"] == "corrupt"


def test_checksum(source):
    item, root, _ = source
    item["provider_md5"] = "0"*32
    with pytest.raises(ValueError, match="MD5"):
        dl.download(item, root)
    assert not list(root.rglob("*.bin"))


def test_disk(source, monkeypatch):
    item, root, calls = source
    monkeypatch.setattr(dl.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
    with pytest.raises(OSError, match="disk space"):
        dl.download(item, root)
    assert calls == [("HEAD", 0)]


def test_retry_limit(source, monkeypatch):
    item, root, calls = source

    def offline(*args):
        calls.append(args)
        raise URLError("offline")

    monkeypatch.setattr(dl, "request", offline)
    with pytest.raises(URLError):
        dl.download(item, root)
    assert len(calls) == 3


@pytest.mark.parametrize("damage,expected", [(False, 5), (True, 0)])
def test_resume_after_truncation(source, monkeypatch, damage, expected):
    item, root, calls = source
    serve = dl.request

    def interrupted(entry, method, offset=0):
        if method == "HEAD":
            return serve(entry, method)
        if offset:
            raise TimeoutError()
        return Response(0, DATA[:5])

    monkeypatch.setattr(dl, "request", interrupted)
    with pytest.raises(TimeoutError):
        dl.download(item, root)
    assert not list(root.rglob("*.bin"))
    if damage:
        next(root.rglob("*.part")).write_bytes(b"xxxxx")
    monkeypatch.setattr(dl, "request", serve)
    result = dl.download(item, root)
    assert calls[-1] == ("GET", expected)
    assert Path(result["local_path"]).read_bytes() == DATA


def test_bad_range(source, monkeypatch):
    item, root, _ = source

    def bad(entry, method, offset=0):
        response = Response(offset, DATA[offset:5])
        response.headers["Content-Range"] = "bytes 0-4/5"
        return response

    monkeypatch.setattr(dl, "request", bad)
    with pytest.raises(ValueError, match="Content-Range"):
        dl.download(item, root)
    assert not list(root.rglob("*.bin"))


def test_wrong_header_without_provider_digest(source):
    item, root, _ = source
    item.update(provider_md5=None, format="COG GeoTIFF")
    with pytest.raises(ValueError, match="TIFF"):
        dl.download(item, root)


def test_ignored_range_restarts_without_append(source, monkeypatch):
    item, root, calls = source

    def serve(entry, method, offset=0):
        calls.append((method, offset))
        return Response(0, DATA if offset else DATA[:3])

    monkeypatch.setattr(dl, "request", serve)
    result = dl.download(item, root)
    assert calls[-1] == ("GET", 3)
    assert Path(result["local_path"]).read_bytes() == DATA


def test_changed_etag(source, monkeypatch):
    item, root, _ = source
    response = Response(0, DATA)
    response.headers["ETag"] = '"other"'
    monkeypatch.setattr(dl, "request", lambda *_: response)
    with pytest.raises(ValueError, match="ETag"):
        dl.download(item, root)


@pytest.mark.parametrize("url", ["http://download.geofabrik.de/a", "https://example.com/a"])
def test_disallowed_url(url):
    with pytest.raises(ValueError, match="Unapproved"):
        dl.request({"url": url}, "HEAD")
