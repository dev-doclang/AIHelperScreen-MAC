"""Đồng bộ thư mục cấu hình tập trung (SMB Share gắn tại /Volumes/... hoặc HTTP) về cache tại máy Mac.

Chỉ chấp nhận file văn bản (.md .txt .yaml .yml .json), giới hạn kích thước, chặn path traversal.
Đồng bộ vào thư mục tạm rồi mới thay thế cache → mất mạng giữa chừng cũng không hỏng cache cũ.
"""
from __future__ import annotations

import json
import logging
import shutil
import time
from pathlib import Path, PurePosixPath
from urllib.parse import urljoin

import httpx

from .config import central_cache_dir

log = logging.getLogger(__name__)

ALLOWED_EXT = {".md", ".txt", ".yaml", ".yml", ".json"}
MAX_FILE_BYTES = 2_000_000
MAX_FILES = 500
STAMP_FILE = ".last_sync"


def _safe_rel(rel: str) -> PurePosixPath | None:
    p = PurePosixPath(rel.replace("\\", "/"))
    if p.is_absolute() or ".." in p.parts or not p.parts:
        return None
    if p.suffix.lower() not in ALLOWED_EXT:
        return None
    return p


def build_manifest(folder: Path) -> dict:
    files = []
    for f in sorted(folder.rglob("*")):
        if not f.is_file() or f.name == "manifest.json":
            continue
        rel = f.relative_to(folder).as_posix()
        if _safe_rel(rel) and f.stat().st_size <= MAX_FILE_BYTES:
            files.append(rel)
    return {"generated": int(time.time()), "files": files[:MAX_FILES]}


def _sync_from_share(src: Path, dest: Path) -> int:
    manifest_path = src / "manifest.json"
    if manifest_path.is_file():
        rels = json.loads(manifest_path.read_text(encoding="utf-8")).get("files", [])
    else:
        rels = build_manifest(src)["files"]
    count = 0
    for rel in rels[:MAX_FILES]:
        p = _safe_rel(rel)
        if not p:
            continue
        s = src / Path(*p.parts)
        if not s.is_file() or s.stat().st_size > MAX_FILE_BYTES:
            continue
        d = dest / Path(*p.parts)
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(s, d)
        count += 1
    return count


def _sync_from_http(base: str, dest: Path, verify: bool = True) -> int:
    if not base.endswith("/"):
        base += "/"
    count = 0
    with httpx.Client(timeout=10, verify=verify, follow_redirects=True) as client:
        r = client.get(urljoin(base, "manifest.json"))
        r.raise_for_status()
        rels = r.json().get("files", [])
        for rel in rels[:MAX_FILES]:
            p = _safe_rel(rel)
            if not p:
                continue
            resp = client.get(urljoin(base, p.as_posix()))
            if resp.status_code != 200 or len(resp.content) > MAX_FILE_BYTES:
                continue
            d = dest / Path(*p.parts)
            d.parent.mkdir(parents=True, exist_ok=True)
            d.write_bytes(resp.content)
            count += 1
    return count


def sync_central(sources: list[str], cache: Path | None = None, verify_tls: bool = True) -> tuple[bool, str]:
    cache = cache or central_cache_dir()
    if not sources:
        return False, "Chưa cấu hình nguồn tập trung"
    errors = []
    for src in sources:
        tmp = cache.parent / (cache.name + ".tmp")
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        try:
            if src.lower().startswith(("http://", "https://")):
                n = _sync_from_http(src, tmp, verify_tls)
            else:
                sp = Path(src).expanduser()
                if not sp.is_dir():
                    raise FileNotFoundError(f"Không truy cập được {src}")
                n = _sync_from_share(sp, tmp)
            (tmp / STAMP_FILE).write_text(f"{int(time.time())}\n{src}", encoding="utf-8")
            old = cache.parent / (cache.name + ".old")
            shutil.rmtree(old, ignore_errors=True)
            if cache.exists():
                cache.rename(old)
            tmp.rename(cache)
            shutil.rmtree(old, ignore_errors=True)
            log.info("Đồng bộ %d file từ %s", n, src)
            return True, f"Đã đồng bộ {n} file từ {src}"
        except Exception as e:
            errors.append(f"{src}: {e}")
            log.warning("Đồng bộ thất bại từ %s: %s", src, e)
            shutil.rmtree(tmp, ignore_errors=True)
    return False, "; ".join(errors)


def last_sync_age_minutes(cache: Path | None = None) -> float | None:
    stamp = (cache or central_cache_dir()) / STAMP_FILE
    try:
        ts = int(stamp.read_text(encoding="utf-8").splitlines()[0])
        return (time.time() - ts) / 60
    except Exception:
        return None
