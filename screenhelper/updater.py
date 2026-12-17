"""Kiểm tra, tải sẵn và áp dụng bản cập nhật từ xa cho macOS (.zip chứa AI Screen Helper.app, không cần Admin/sudo).

Định dạng ``version.json`` đặt tại ``http://192.168.10.65:7020/updates/mac/version.json`` (hoặc SMB Share)::

    {
      "version": "0.1.1",
      "package": "AIScreenHelper-macOS-arm64.zip",
      "sha256": "<mã băm sha256 của gói .zip>",
      "notes": "Cải thiện độ chính xác & sửa lỗi...",
      "overwrite_config": false
    }

Trên macOS, giải nén bằng ``/usr/bin/ditto -x -k`` sau khi đã kiểm tra path-traversal để bảo toàn 100% symlink
trong ``Contents/Frameworks``, quyền thực thi ``+x`` và chữ ký ``codesign`` (giữ nguyên quyền TCC).
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import logging
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import sys
import threading
from typing import Any, Callable
from urllib.parse import urljoin
import zipfile

import httpx

from .config import (
    APP_DISPLAY_NAME,
    APP_NAME,
    APP_VERSION,
    Config,
    app_dir,
    bundle_root,
    central_cache_dir,
    load_config,
    user_data_dir,
)

log = logging.getLogger(__name__)

MAX_UPDATE_BYTES = 600 * 1024 * 1024
APP_BUNDLE_NAME = f"{APP_DISPLAY_NAME}.app"


@dataclass
class UpdateInfo:
    version: str
    package: str
    sha256: str = ""
    notes: str = ""
    base_source: str = ""
    overwrite_config: bool = False
    package_kind: str = "zip"
    staged_path: Path | None = None
    ready: bool = False


def parse_version(v: str) -> tuple[int, ...]:
    nums: list[int] = []
    for part in str(v or "").strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        nums.append(int(digits) if digits else 0)
    return tuple(nums or [0])


def is_newer_version(candidate: str, current: str = APP_VERSION) -> bool:
    return parse_version(candidate) > parse_version(current)


def _infer_package_kind(pkg_ref: str) -> str:
    low = (pkg_ref or "").split("?")[0].strip().lower()
    if low.endswith(".dmg"):
        return "dmg"
    return "zip"


def _is_http_url(s: str) -> bool:
    low = (s or "").strip().lower()
    return low.startswith("http://") or low.startswith("https://")


def _parent_http_base(url: str) -> str:
    no_q = url.split("?", 1)[0].split("#", 1)[0]
    if no_q.lower().endswith(".json") and "/" in no_q:
        return no_q.rsplit("/", 1)[0]
    return no_q.rstrip("/")


def has_update_source(cfg: Config | None = None, cache_dir: Path | None = None) -> bool:
    c = cfg or load_config()
    if str(c.get("update.feed_url", "") or "").strip():
        return True
    if any(str(s or "").strip() for s in (c.get("central.sources", []) or [])):
        return True
    cache = cache_dir or central_cache_dir()
    return (cache / "version.json").is_file()


def verify_zip_members_safe(zip_path: Path, dest_dir: Path) -> None:
    """Chặn tuyệt đối path traversal (``..`` hoặc đường dẫn tuyệt đối) trước khi giải nén."""
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            rel = PurePosixPath(member.filename.replace("\\", "/"))
            if rel.is_absolute() or ".." in rel.parts or not rel.parts:
                raise ValueError(f"Đường dẫn không an toàn trong gói cập nhật: {member.filename}")
            target = (dest_resolved / Path(*rel.parts)).resolve()
            if dest_resolved not in target.parents and target != dest_resolved:
                raise ValueError(f"Phát hiện path traversal trong gói cập nhật: {member.filename}")


def safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
    verify_zip_members_safe(zip_path, dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin" and Path("/usr/bin/ditto").is_file():
        cp = subprocess.run(
            ["/usr/bin/ditto", "-x", "-k", str(zip_path), str(dest_dir)],
            capture_output=True,
            text=True,
            timeout=90.0,
        )
        if cp.returncode != 0:
            raise RuntimeError(f"ditto giải nén gói cập nhật thất bại: {(cp.stderr or '').strip()}")
        return

    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            rel = PurePosixPath(member.filename.replace("\\", "/"))
            target = (dest_resolved / Path(*rel.parts)).resolve()
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                unix_mode = (member.external_attr >> 16) & 0o777
                if unix_mode:
                    try:
                        os.chmod(target, unix_mode)
                    except Exception:
                        pass


def _find_extracted_app_bundle(extract_dir: Path) -> Path | None:
    """Tìm ``*.app`` hợp lệ bên trong thư mục vừa giải nén."""
    direct = extract_dir / APP_BUNDLE_NAME
    if direct.is_dir() and (direct / "Contents" / "MacOS").is_dir():
        return direct
    for candidate in sorted(extract_dir.glob("*.app")):
        if candidate.is_dir() and (candidate / "Contents" / "MacOS").is_dir():
            return candidate
    # Fallback cho gói zip phẳng trong unit test
    if (extract_dir / APP_NAME).is_file() or (extract_dir / "Contents" / "MacOS").is_dir():
        return extract_dir
    return None


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            blk = f.read(1024 * 1024)
            if not blk:
                break
            h.update(blk)
    return h.hexdigest().lower()


def _update_http_auth(cfg: Config | None) -> httpx.BasicAuth | None:
    if cfg is None:
        return None
    user = str(cfg.get("update.username", "") or "").strip()
    pw = str(cfg.get("update.password", "") or "")
    if user and pw:
        return httpx.BasicAuth(user, pw)
    return None


def _read_version_json_from_source(
    source: str,
    verify_tls: bool = True,
    auth: httpx.Auth | None = None,
) -> tuple[dict[str, Any], str]:
    src = source.strip()
    if _is_http_url(src):
        ver_url = src if src.lower().split("?")[0].endswith(".json") else urljoin(src.rstrip("/") + "/", "version.json")
        base = _parent_http_base(ver_url)
        with httpx.Client(timeout=12.0, verify=verify_tls, follow_redirects=True, auth=auth) as cli:
            r = cli.get(ver_url)
            if r.status_code == 401:
                raise PermissionError("Máy chủ cập nhật yêu cầu tài khoản/mật khẩu (HTTP 401)")
            r.raise_for_status()
            data = r.json()
        if not isinstance(data, dict):
            raise ValueError("version.json không phải JSON object")
        return data, base

    p = Path(src).expanduser()
    ver_path = p if p.suffix.lower() == ".json" else (p / "version.json")
    if not ver_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy {ver_path}")
    data = json.loads(ver_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("version.json không phải JSON object")
    return data, str(ver_path.parent)


def _download_package(
    pkg_ref: str,
    base_source: str,
    out_file: Path,
    verify_tls: bool = True,
    on_progress: Callable[[int], None] | None = None,
    auth: httpx.Auth | None = None,
) -> None:
    if _is_http_url(pkg_ref):
        url = pkg_ref
    elif _is_http_url(base_source):
        url = urljoin(_parent_http_base(base_source) + "/", pkg_ref)
    else:
        url = ""

    if url:
        with httpx.Client(timeout=120.0, verify=verify_tls, follow_redirects=True, auth=auth) as cli:
            with cli.stream("GET", url) as r:
                if r.status_code == 401:
                    raise PermissionError("Máy chủ cập nhật yêu cầu tài khoản/mật khẩu (HTTP 401)")
                r.raise_for_status()
                total = int(r.headers.get("content-length") or 0)
                if total > MAX_UPDATE_BYTES:
                    raise ValueError("Gói cập nhật vượt quá giới hạn kích thước cho phép")
                downloaded = 0
                last_pct = -1
                with open(out_file, "wb") as f:
                    for chunk in r.iter_bytes(65536):
                        downloaded += len(chunk)
                        if downloaded > MAX_UPDATE_BYTES:
                            raise ValueError("Gói cập nhật vượt quá giới hạn kích thước cho phép")
                        f.write(chunk)
                        if on_progress and total > 0:
                            pct = min(99, int(downloaded * 100 / total))
                            if pct != last_pct:
                                last_pct = pct
                                on_progress(pct)
        if on_progress:
            on_progress(100)
        return

    src_path = Path(pkg_ref).expanduser() if Path(pkg_ref).expanduser().is_absolute() else (Path(base_source).expanduser() / pkg_ref)
    if not src_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy gói cập nhật: {src_path}")
    total = src_path.stat().st_size
    if total > MAX_UPDATE_BYTES:
        raise ValueError("Gói cập nhật vượt quá giới hạn kích thước cho phép")
    copied = 0
    last_pct = -1
    with open(src_path, "rb") as src, open(out_file, "wb") as dst:
        while True:
            buf = src.read(256 * 1024)
            if not buf:
                break
            dst.write(buf)
            copied += len(buf)
            if on_progress and total > 0:
                pct = min(99, int(copied * 100 / total))
                if pct != last_pct:
                    last_pct = pct
                    on_progress(pct)
    if on_progress:
        on_progress(100)


def _stage_dir_for(version: str) -> Path:
    safe_ver = "".join(ch for ch in version if ch.isalnum() or ch in "._-") or "unknown"
    return user_data_dir() / "updates" / safe_ver


def _check_already_staged(info: UpdateInfo) -> UpdateInfo:
    stage_root = _stage_dir_for(info.version)
    ready_flag = stage_root / ".ready"
    if not ready_flag.is_file():
        return info
    try:
        meta = json.loads(ready_flag.read_text(encoding="utf-8"))
        if str(meta.get("version") or "") != info.version:
            return info
        if info.sha256 and str(meta.get("sha256") or "").lower() != info.sha256:
            return info
        staged = Path(str(meta.get("staged_path") or ""))
        if staged.exists():
            info.staged_path = staged
            info.ready = True
    except Exception:
        pass
    return info


def fetch_update_info(
    cfg: Config | None = None,
    cache_dir: Path | None = None,
    current_version: str = APP_VERSION,
) -> tuple[UpdateInfo | None, str]:
    c = cfg or load_config()
    cache = cache_dir or central_cache_dir()
    verify_tls = bool(c.llm.get("verify_tls", True))
    auth = _update_http_auth(c)

    candidates: list[str] = []
    feed = str(c.get("update.feed_url", "") or "").strip()
    if feed:
        candidates.append(feed)
    for src in c.get("central.sources", []) or []:
        s = str(src or "").strip()
        if s and s not in candidates:
            candidates.append(s)

    raw_data: dict[str, Any] | None = None
    base_src = ""
    errors: list[str] = []

    for src in candidates:
        try:
            raw_data, base_src = _read_version_json_from_source(src, verify_tls=verify_tls, auth=auth)
            break
        except Exception as e:
            errors.append(f"{src}: {e}")

    if raw_data is None:
        ver_file = cache / "version.json"
        if ver_file.is_file():
            try:
                raw_data = json.loads(ver_file.read_text(encoding="utf-8"))
                stamp = cache / ".last_sync"
                if stamp.is_file():
                    lines = stamp.read_text(encoding="utf-8").splitlines()
                    if len(lines) >= 2:
                        base_src = lines[1].strip()
                if not base_src:
                    srcs = c.get("central.sources", []) or []
                    base_src = str(srcs[0]) if srcs else ""
            except Exception as e:
                return None, f"version.json không hợp lệ: {e}"
        elif errors:
            return None, f"Không kiểm tra được cập nhật ({errors[0]})"
        elif not candidates:
            return None, "Chưa cấu hình địa chỉ kiểm tra cập nhật (update.feed_url)"
        else:
            return None, "Chưa có version.json"

    remote_ver = str(raw_data.get("version") or "").strip()
    pkg = str(raw_data.get("package") or "").strip()
    sha = str(raw_data.get("sha256") or "").strip().lower()
    notes = str(raw_data.get("notes") or "").strip()
    overwrite_cfg = bool(raw_data.get("overwrite_config", False))

    if not remote_ver or not pkg:
        return None, "version.json thiếu trường version hoặc package"
    # Bỏ qua gói .exe của Windows nếu ai đó trỏ nhầm vào thư mục update chung thay vì /updates/mac/
    if pkg.lower().split("?")[0].endswith(".exe"):
        return None, "Nguồn cập nhật đang trỏ tới gói .exe của Windows (cần trỏ tới /updates/mac/)"
    if not is_newer_version(remote_ver, current_version):
        return None, f"Đang dùng bản mới nhất (v{current_version})"

    info = UpdateInfo(
        version=remote_ver,
        package=pkg,
        sha256=sha,
        notes=notes,
        base_source=base_src,
        overwrite_config=overwrite_cfg,
        package_kind=_infer_package_kind(pkg),
    )
    info = _check_already_staged(info)
    return info, "Có phiên bản mới, cập nhật ngay"


def stage_update(
    info: UpdateInfo,
    cfg: Config | None = None,
    on_progress: Callable[[int], None] | None = None,
) -> UpdateInfo:
    """Tải và kiểm tra SHA-256 của gói cập nhật macOS vào ~/Library/Application Support/AIScreenHelper/updates."""
    info = _check_already_staged(info)
    if info.ready and info.staged_path is not None:
        if on_progress:
            on_progress(100)
        return info

    c = cfg or load_config()
    verify_tls = bool(c.llm.get("verify_tls", True))
    auth = _update_http_auth(c)
    stage_root = _stage_dir_for(info.version)
    shutil.rmtree(stage_root, ignore_errors=True)
    stage_root.mkdir(parents=True, exist_ok=True)

    ext = ".dmg" if info.package_kind == "dmg" else ".zip"
    dl_path = stage_root / f"package{ext}"

    try:
        _download_package(
            info.package,
            info.base_source,
            dl_path,
            verify_tls=verify_tls,
            on_progress=on_progress,
            auth=auth,
        )
        actual_sha = _sha256_file(dl_path)
        if info.sha256 and actual_sha != info.sha256:
            raise ValueError("Mã kiểm tra SHA-256 của bản cập nhật không khớp")

        if info.package_kind == "zip":
            extract_dir = stage_root / "extracted"
            safe_extract_zip(dl_path, extract_dir)
            dl_path.unlink(missing_ok=True)
            app_bundle = _find_extracted_app_bundle(extract_dir)
            if app_bundle is None:
                raise ValueError("Gói cập nhật .zip không chứa AI Screen Helper.app hợp lệ")
            if sys.platform == "darwin":
                subprocess.run(
                    ["/usr/bin/xattr", "-dr", "com.apple.quarantine", str(app_bundle)],
                    capture_output=True,
                    timeout=5.0,
                )
            staged_target = app_bundle
        else:
            staged_target = dl_path

        ready_meta = {
            "version": info.version,
            "kind": info.package_kind,
            "staged_path": str(staged_target),
            "sha256": info.sha256 or actual_sha,
        }
        (stage_root / ".ready").write_text(json.dumps(ready_meta, ensure_ascii=False), encoding="utf-8")
        info.staged_path = staged_target
        info.ready = True
        log.info("Đã tải sẵn bản cập nhật macOS %s tại %s", info.version, staged_target)
        return info
    except Exception:
        shutil.rmtree(stage_root, ignore_errors=True)
        raise


def current_app_bundle_target() -> Path:
    broot = bundle_root()
    if broot is not None:
        return broot
    return Path.home() / "Applications" / APP_BUNDLE_NAME


def build_macos_update_script(
    staged_app: Path,
    dest_app: Path,
    wait_pid: int,
    overwrite_config: bool,
    user_cfg_file: Path,
) -> str:
    """Sinh script POSIX sh nguyên tử để thay thế gói .app sau khi tiến trình hiện tại thoát (không cần sudo)."""
    fallback_app = Path.home() / "Applications" / dest_app.name

    def _q(p: Path | str) -> str:
        return "'" + str(p).replace("'", "'\"'\"'") + "'"

    lines = [
        "#!/bin/sh",
        f"WAIT_PID={int(wait_pid)}",
        f"SRC_APP={_q(staged_app)}",
        f"DEST_APP={_q(dest_app)}",
        f"FALLBACK_APP={_q(fallback_app)}",
        f"USER_CFG={_q(user_cfg_file)}",
        f"OVERWRITE_CFG={'1' if overwrite_config else '0'}",
        "i=0",
        'while [ "$i" -lt 60 ]; do',
        '  if ! kill -0 "$WAIT_PID" 2>/dev/null; then break; fi',
        "  sleep 0.15",
        "  i=$((i + 1))",
        "done",
        'kill -9 "$WAIT_PID" 2>/dev/null || true',
        "sleep 0.25",
        'DEST_PARENT=$(dirname "$DEST_APP")',
        'if [ ! -w "$DEST_PARENT" ]; then',
        '  mkdir -p "$(dirname "$FALLBACK_APP")"',
        '  DEST_APP="$FALLBACK_APP"',
        "fi",
        'if [ "$OVERWRITE_CFG" = "1" ] && [ -f "$USER_CFG" ]; then',
        '  rm -f "$USER_CFG"',
        "fi",
        '/usr/bin/xattr -dr com.apple.quarantine "$SRC_APP" 2>/dev/null || true',
        'OLD_APP="${DEST_APP}.old"',
        'rm -rf "$OLD_APP"',
        'if [ -e "$DEST_APP" ]; then mv "$DEST_APP" "$OLD_APP"; fi',
        'if /usr/bin/ditto "$SRC_APP" "$DEST_APP"; then',
        '  rm -rf "$OLD_APP"',
        "else",
        '  if [ -e "$OLD_APP" ] && [ ! -e "$DEST_APP" ]; then mv "$OLD_APP" "$DEST_APP"; fi',
        "fi",
        '/usr/bin/open -n "$DEST_APP" >/dev/null 2>&1 &',
    ]
    return "\n".join(lines) + "\n"


def launch_update_and_prepare_restart(
    info: UpdateInfo,
    install_target: Path | None = None,
    pid: int | None = None,
) -> Path:
    if not info.ready or info.staged_path is None:
        raise RuntimeError("Bản cập nhật chưa được tải sẵn.")

    if info.package_kind == "dmg":
        if sys.platform == "darwin":
            subprocess.Popen(["/usr/bin/open", str(info.staged_path)], start_new_session=True)
        return info.staged_path

    dest_app = install_target or current_app_bundle_target()
    cur_pid = os.getpid() if pid is None else pid
    sh_script = info.staged_path.parent / "apply_update.sh"
    script_body = build_macos_update_script(
        staged_app=info.staged_path,
        dest_app=dest_app,
        wait_pid=cur_pid,
        overwrite_config=info.overwrite_config,
        user_cfg_file=user_data_dir() / "config.yaml",
    )
    sh_script.write_text(script_body, encoding="utf-8")
    try:
        sh_script.chmod(sh_script.stat().st_mode | stat.S_IXUSR)
    except Exception:
        pass

    if sys.platform == "darwin":
        subprocess.Popen(
            ["/bin/sh", str(sh_script)],
            start_new_session=True,
            close_fds=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    return sh_script


def cleanup_applied_updates(current_version: str = APP_VERSION) -> str | None:
    updates_root = user_data_dir() / "updates"
    if not updates_root.is_dir():
        return None
    just_updated_to: str | None = None
    cur_tup = parse_version(current_version)
    for child in list(updates_root.iterdir()):
        if not child.is_dir():
            continue
        ver_tup = parse_version(child.name)
        if ver_tup <= cur_tup:
            if ver_tup == cur_tup and (child / ".ready").is_file():
                just_updated_to = current_version
            shutil.rmtree(child, ignore_errors=True)
    return just_updated_to


def stage_update_if_available(cache_dir: Path | None = None) -> tuple[bool, str]:
    info, msg = fetch_update_info(cache_dir=cache_dir)
    if info is None:
        return False, msg
    if info.ready:
        return True, f"Bản {info.version} đã sẵn sàng áp dụng"
    try:
        stage_update(info)
        return True, f"Đã tải sẵn bản cập nhật {info.version}"
    except Exception as e:
        log.warning("Không tải được bản cập nhật %s: %s", info.version, e)
        return False, str(e)


def check_and_stage_update_background() -> None:
    if not getattr(sys, "frozen", False):
        return
    threading.Thread(target=stage_update_if_available, daemon=True).start()
