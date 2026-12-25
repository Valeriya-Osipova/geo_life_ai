"""Pinned HTTPS downloads. Default action is metadata inspection only."""
import argparse
import fcntl
import hashlib
import json
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

HOSTS = {"download.geofabrik.de", "esa-worldcover.s3.eu-central-1.amazonaws.com"}
RESERVE = 64 * 1024**2
BLOCK = 256 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(item, method, offset=0):
    url = item["url"]
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc not in HOSTS:
        raise ValueError("Unapproved URL")
    headers = {"Accept-Encoding": "identity", "If-Match": f'"{item["etag"]}"'}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    req = Request(url, method=method, headers=headers)
    return build_opener(NoRedirect()).open(req, timeout=30)


def check_response(response, item, offset=0):
    size = item["size_bytes"]
    h = response.headers
    if response.status != (206 if offset else 200):
        raise ValueError("Unexpected status")
    if h.get("ETag") != f'"{item["etag"]}"' or h.get("Content-Length") != str(size-offset):
        raise ValueError("Size or ETag changed")
    if offset and h.get("Content-Range") != f"bytes {offset}-{size-1}/{size}":
        raise ValueError("Wrong Content-Range")


def retry(action):
    for attempt in range(3):
        try:
            return action()
        except (URLError, TimeoutError, ConnectionError, HTTPException, EOFError) as exc:
            if isinstance(exc, HTTPError) and exc.code not in (408, 429, 500, 502, 503, 504):
                raise
            if attempt == 2:
                raise
            time.sleep(2**attempt)


def probe(item):
    def inspect():
        with request(item, "HEAD") as response:
            check_response(response, item)
            return response.headers.get("Accept-Ranges") == "bytes"
    return retry(inspect)


def digest(path, algorithm="sha256"):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


def write_json(path, info):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    tmp.replace(path)


def download(item, root=Path("data/raw")):
    name = Path(urlsplit(item["url"]).path).name
    keys = (item["source_id"], item["version"], name)
    if not all(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", k) for k in keys):
        raise ValueError("Invalid path")
    path = root.joinpath(*keys)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(name + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return _download(item, path)


def _download(item, path):
    name = path.name
    part = path.with_name(name + ".part")
    manifest = path.with_name(name + ".json")
    size = item["size_bytes"]
    if size <= 0 or not item["etag"]:
        raise ValueError("Expected size and ETag required")
    info = {**item, "local_path": str(path), "downloaded_at": None,
            "sha256": None, "verification_status": "pending"}
    previous = json.loads(manifest.read_text()) if manifest.exists() else {}
    same = all(k in previous and previous[k] == v for k, v in item.items())
    if path.exists():
        if not same:
            raise ValueError("Existing file without matching metadata; inspect manually")
        if (previous.get("verification_status") == "verified" and path.stat().st_size == size
                and digest(path) == previous["sha256"]):
            if item["provider_md5"] and digest(path, "md5") != item["provider_md5"]:
                raise ValueError("Cached MD5 mismatch")
            return previous
        write_json(manifest, {**previous, "verification_status": "corrupt"})
        raise ValueError("Local file damaged; quarantine before retry")

    ranges = probe(item)
    resume = (ranges and same and previous.get("verification_status") == "partial"
              and part.exists() and 0 < part.stat().st_size < size
              and previous.get("partial_sha256") == digest(part))

    def transfer():
        nonlocal resume
        start = part.stat().st_size if resume else 0
        if shutil.disk_usage(path.parent).free < size-start+RESERVE:
            raise OSError("Insufficient disk space")
        write_json(manifest, info)
        with request(item, "GET", start) as response:
            if start and response.status == 200:
                start = 0
                if shutil.disk_usage(path.parent).free < size+RESERVE:
                    raise OSError("Insufficient disk space for restart")
            check_response(response, item, start)
            total = start
            with part.open("ab" if start else "wb") as target:
                resume = ranges
                while total < size:
                    chunk = response.read(min(BLOCK, size-total))
                    if not chunk:
                        raise EOFError("Truncated transfer")
                    target.write(chunk)
                    total += len(chunk)
                    if total == size or total % (4 * 1024**2) == 0 or start:
                        print(f"\r{name} {total}/{size} ({total/size:.1%})", end="", file=sys.stderr)
            print(file=sys.stderr)

    try:
        retry(transfer)
        with part.open("rb") as stream:
            head = stream.read(32)
        if item["format"] == "osm.pbf" and b"OSMHeader" not in head:
            raise ValueError("Invalid PBF header")
        if item["format"] == "COG GeoTIFF" and head[:4] not in (b"II*\x00", b"MM\x00*"):
            raise ValueError("Invalid TIFF header")
        if part.stat().st_size != size:
            raise ValueError("Invalid file length")
        if item["provider_md5"] and digest(part, "md5") != item["provider_md5"]:
            raise ValueError("MD5 mismatch")
        sha = digest(part)
        if same and previous.get("sha256") and previous["sha256"] != sha:
            raise ValueError("Previous SHA-256 mismatch")
    except (Exception, KeyboardInterrupt):
        if part.exists() and resume and 0 < part.stat().st_size < size:
            info.update(verification_status="partial", partial_sha256=digest(part))
        else:
            info.update(verification_status="failed")
        write_json(manifest, info)
        raise
    info.update(verification_status="verified", sha256=sha,
                downloaded_at=datetime.now(timezone.utc).isoformat())
    part.replace(path)
    write_json(manifest, info)
    return info


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", choices=["geofabrik_osm", "worldcover"])
    args = parser.parse_args()
    for entry in json.loads(Path("configs/sources.json").read_text()):
        if not args.download:
            print(entry["url"], entry["size_bytes"], "ranges:", probe(entry))
        elif entry["source_id"] == args.download:
            print(json.dumps(download(entry)))
