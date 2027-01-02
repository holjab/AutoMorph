"""
Morphe Desktop JAR Version Checker & Updater for AutoMorph Web Portal.

Inspects the locally installed tools/morphe.jar (and morphe-desktop-*.jar target),
queries GitHub Releases for MorpheApp/morphe-desktop (stable releases only),
and supports safe, verified in-place replacement with atomic symlink swap.
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from typing import Any
from zipfile import BadZipFile, ZipFile, is_zipfile

import requests

from . import mutex, update_checker

logger = logging.getLogger("automorph.morphe_updater")

ROOT_DIR = Path(os.getenv("AUTOMORPH_ROOT", Path(__file__).resolve().parent.parent.parent))
TOOLS_DIR = ROOT_DIR / "tools"
MORPHE_SYMLINK = TOOLS_DIR / "morphe.jar"

DEFAULT_MORPHE_REPO = "MorpheApp/morphe-desktop"
CACHE_TTL_SECONDS = 1800.0  # 30 minutes
FORCE_COOLDOWN_SECONDS = 60.0  # 60 seconds cooldown for manual 'Check Again'
REQUEST_TIMEOUT_SECONDS = 6.0
DOWNLOAD_TIMEOUT_SECONDS = 120.0

_JAR_VERSION_RE = re.compile(r"^morphe-desktop-(\d+(?:\.\d+)*(?:-[a-zA-Z0-9.]+)?)-all\.jar$", re.IGNORECASE)
_FALLBACK_VERSION_RE = re.compile(r"morphe-desktop-v?(\d+(?:\.\d+)*(?:-[a-zA-Z0-9.]+)?)", re.IGNORECASE)

_cache_lock = threading.Lock()
_install_lock = threading.Lock()
_cache: dict[str, Any] = {
    "data": None,
    "etag": None,
    "last_check_time": 0.0,
}


def _ensure_proxy_configured() -> None:
    try:
        import sys
        scripts_dir = str(ROOT_DIR / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import proxy_utils
        proxy_utils.setup_proxy()
    except Exception:
        pass


def reset_cache() -> None:
    """Clears the in-memory Morphe release cache."""
    with _cache_lock:
        _cache["data"] = None
        _cache["etag"] = None
        _cache["last_check_time"] = 0.0


def _extract_version_from_filename(filename: str) -> str | None:
    match = _JAR_VERSION_RE.match(filename)
    if match:
        return match.group(1)
    fallback = _FALLBACK_VERSION_RE.search(filename)
    if fallback:
        return fallback.group(1)
    return None


def _extract_version_from_manifest(jar_path: Path) -> str | None:
    """Reads Implementation-Version from META-INF/MANIFEST.MF inside a JAR."""
    try:
        with ZipFile(jar_path, "r") as zf:
            if "META-INF/MANIFEST.MF" not in zf.namelist():
                return None
            manifest = zf.read("META-INF/MANIFEST.MF").decode("utf-8", errors="ignore")
        for line in manifest.splitlines():
            if line.lower().startswith("implementation-version:"):
                val = line.split(":", 1)[1].strip()
                if val:
                    return val.lstrip("v")
    except Exception as e:
        logger.debug(f"Could not read manifest from {jar_path}: {e}")
    return None


def get_local_morphe_version() -> dict[str, Any]:
    """
    Resolves the currently installed Morphe Desktop version from tools/morphe.jar
    (following symlinks to morphe-desktop-<ver>-all.jar and falling back to MANIFEST.MF).
    """
    target_path: Path | None = None

    if MORPHE_SYMLINK.exists() or MORPHE_SYMLINK.is_symlink():
        try:
            resolved = MORPHE_SYMLINK.resolve()
            if resolved.is_file():
                target_path = resolved
        except OSError:
            target_path = None

    if target_path is None and TOOLS_DIR.is_dir():
        candidates = sorted((p for p in TOOLS_DIR.glob("morphe-desktop-*.jar") if p.is_file()), reverse=True)
        if candidates:
            target_path = candidates[0]

    if target_path is None:
        return {
            "valid": False,
            "version": "unknown",
            "tag": "unknown",
            "filename": None,
            "path": None,
        }

    version = _extract_version_from_filename(target_path.name) or _extract_version_from_manifest(target_path)
    if not version:
        return {
            "valid": False,
            "version": "unknown",
            "tag": "unknown",
            "filename": target_path.name,
            "path": str(target_path),
        }

    clean_ver = version.lstrip("v")
    return {
        "valid": True,
        "version": clean_ver,
        "tag": f"v{clean_ver}",
        "filename": target_path.name,
        "path": str(target_path),
    }


def _select_jar_asset(release: dict[str, Any]) -> dict[str, Any] | None:
    """Finds the morphe-desktop-*-all.jar (or fallback .jar) asset from a GitHub release."""
    assets = release.get("assets")
    if not isinstance(assets, list):
        return None

    jar_assets = [
        a for a in assets
        if isinstance(a, dict) and str(a.get("name") or "").lower().endswith(".jar")
    ]
    if not jar_assets:
        return None

    preferred = next(
        (a for a in jar_assets if str(a.get("name") or "").lower().endswith("-all.jar")),
        None,
    )
    return preferred or jar_assets[0]


def _build_error_result(
    local_info: dict[str, Any],
    error_msg: str,
) -> dict[str, Any]:
    return {
        "update_available": None,
        "status": "error",
        "current_version": local_info["version"],
        "current_tag": local_info["tag"],
        "current_filename": local_info["filename"],
        "error": error_msg,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "cached": False,
        "cooldown": False,
        "cooldown_remaining": 0,
    }


def check_morphe_updates(force: bool = False) -> dict[str, Any]:
    """
    Checks GitHub Releases for MorpheApp/morphe-desktop (stable 'main' releases only).
    Supports ETag caching, 30-minute TTL, and 60-second cooldown on force=True.
    """
    now = time.time()
    local_info = get_local_morphe_version()
    local_version = local_info["version"]
    local_tag = local_info["tag"]
    local_filename = local_info["filename"]

    with _cache_lock:
        cached_data = dict(_cache["data"]) if isinstance(_cache["data"], dict) else None
        cached_etag = _cache["etag"]
        last_check = _cache["last_check_time"]

    time_since_last = now - last_check
    local_matches_cache = (
        cached_data is not None and cached_data.get("current_version") == local_version
    )

    if force and local_matches_cache and time_since_last < FORCE_COOLDOWN_SECONDS:
        remaining = max(1, int(FORCE_COOLDOWN_SECONDS - time_since_last))
        cached_data["cooldown"] = True
        cached_data["cooldown_remaining"] = remaining
        cached_data["cached"] = True
        return cached_data

    if not force and local_matches_cache and time_since_last < CACHE_TTL_SECONDS:
        cached_data["cached"] = True
        cached_data["cooldown"] = False
        cached_data["cooldown_remaining"] = 0
        return cached_data

    repo = os.getenv("MORPHE_GITHUB_REPOSITORY", DEFAULT_MORPHE_REPO).strip() or DEFAULT_MORPHE_REPO
    url = f"https://api.github.com/repos/{repo}/releases"
    params = {"per_page": 20}

    headers: dict[str, str] = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "AutoMorph-MorpheUpdater",
    }
    github_token = os.getenv("GITHUB_TOKEN")
    if github_token and github_token.strip():
        headers["Authorization"] = f"Bearer {github_token.strip()}"

    if cached_etag and local_matches_cache:
        headers["If-None-Match"] = cached_etag

    try:
        _ensure_proxy_configured()
        res = requests.get(url, params=params, headers=headers, timeout=REQUEST_TIMEOUT_SECONDS)

        if res.status_code == 304 and local_matches_cache:
            with _cache_lock:
                _cache["last_check_time"] = now
            cached_data["cached"] = True
            cached_data["cooldown"] = False
            cached_data["cooldown_remaining"] = 0
            cached_data["checked_at"] = datetime.now(timezone.utc).isoformat()
            return cached_data

        if res.status_code == 403:
            err_res = _build_error_result(
                local_info,
                "GitHub API rate limit exceeded when checking Morphe Desktop releases. Try again later.",
            )
            with _cache_lock:
                _cache["last_check_time"] = now
                _cache["data"] = err_res
            return err_res

        if res.status_code == 404:
            err_res = _build_error_result(
                local_info,
                f"Morphe Desktop repository or releases not found ({repo}).",
            )
            with _cache_lock:
                _cache["last_check_time"] = now
                _cache["data"] = err_res
            return err_res

        res.raise_for_status()
        etag = res.headers.get("ETag")
        releases = res.json()

        # Main / stable releases only (non-draft, non-prerelease)
        target_release = None
        if isinstance(releases, list):
            target_release = next(
                (r for r in releases if isinstance(r, dict) and not r.get("draft") and not r.get("prerelease")),
                None,
            )

        # Fallback to /releases/latest if the newest 20 items were all prereleases/drafts
        if target_release is None and isinstance(releases, list) and len(releases) >= 20:
            try:
                latest_res = requests.get(
                    f"https://api.github.com/repos/{repo}/releases/latest",
                    headers={k: v for k, v in headers.items() if k != "If-None-Match"},
                    timeout=REQUEST_TIMEOUT_SECONDS,
                )
                if latest_res.status_code == 200:
                    latest_json = latest_res.json()
                    if isinstance(latest_json, dict) and not latest_json.get("draft") and not latest_json.get("prerelease"):
                        target_release = latest_json
            except requests.RequestException:
                pass

        if not target_release:
            result = {
                "update_available": False,
                "status": "up_to_date",
                "current_version": local_version,
                "current_tag": local_tag,
                "current_filename": local_filename,
                "latest_version": local_version,
                "latest_tag": local_tag,
                "release_name": "No Stable Releases Found",
                "release_notes": "No stable Morphe Desktop releases were found on GitHub.",
                "release_url": None,
                "published_at": None,
                "asset_name": None,
                "asset_url": None,
                "asset_size": None,
                "checked_at": datetime.now(timezone.utc).isoformat(),
                "cached": False,
                "cooldown": False,
                "cooldown_remaining": 0,
                "error": None,
            }
            with _cache_lock:
                _cache["last_check_time"] = now
                if etag:
                    _cache["etag"] = etag
                _cache["data"] = result
            return result

        rel_tag = str(target_release.get("tag_name") or "").strip()
        rel_name = str(target_release.get("name") or rel_tag).strip()
        rel_body = str(target_release.get("body") or "No release notes provided.").strip()
        rel_url = target_release.get("html_url")
        published_at = target_release.get("published_at") or target_release.get("created_at")

        asset = _select_jar_asset(target_release)
        asset_name = str(asset.get("name")).strip() if asset and asset.get("name") else None
        asset_url = str(asset.get("browser_download_url")).strip() if asset and asset.get("browser_download_url") else None
        asset_size = asset.get("size") if asset else None

        clean_remote_ver = rel_tag.lstrip("v") if rel_tag.startswith("v") else rel_tag

        update_available = False
        if local_info["valid"] and rel_tag:
            local_parsed = update_checker.parse_semver(local_version)
            remote_parsed = update_checker.parse_semver(rel_tag)
            if rel_tag.lower() == local_tag.lower():
                update_available = False
            elif remote_parsed > local_parsed:
                update_available = True
            elif remote_parsed == local_parsed and remote_parsed != (0, 0, 0, 0, 0):
                update_available = clean_remote_ver != local_version

        result = {
            "update_available": update_available,
            "status": "update_available" if update_available else "up_to_date",
            "current_version": local_version,
            "current_tag": local_tag,
            "current_filename": local_filename,
            "latest_version": clean_remote_ver,
            "latest_tag": rel_tag,
            "release_name": rel_name,
            "release_notes": rel_body,
            "release_url": rel_url,
            "published_at": published_at,
            "asset_name": asset_name,
            "asset_url": asset_url,
            "asset_size": asset_size,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "cached": False,
            "cooldown": False,
            "cooldown_remaining": 0,
            "error": None,
        }

        with _cache_lock:
            _cache["last_check_time"] = now
            if etag:
                _cache["etag"] = etag
            _cache["data"] = result
        return result

    except requests.RequestException as e:
        logger.warning(f"Network error checking Morphe Desktop releases: {e}")
        err_res = _build_error_result(local_info, f"Could not reach GitHub Releases: {e}")
        with _cache_lock:
            _cache["last_check_time"] = now
            _cache["data"] = err_res
        return err_res
    except Exception as e:
        logger.exception("Unexpected error during Morphe Desktop release check")
        return _build_error_result(local_info, f"Unexpected error during release check: {e}")


def _verify_jar_candidate(jar_path: Path) -> None:
    """Validates that the downloaded JAR is a non-corrupt ZIP and executes --version cleanly."""
    if not jar_path.is_file() or jar_path.stat().st_size == 0:
        raise RuntimeError("Downloaded JAR file is empty.")

    if not is_zipfile(jar_path):
        raise RuntimeError("Downloaded file is not a valid JAR/ZIP archive.")

    try:
        with ZipFile(jar_path, "r") as zf:
            bad_member = zf.testzip()
            if bad_member is not None:
                raise RuntimeError(f"Downloaded JAR failed integrity check at '{bad_member}'.")
    except BadZipFile as e:
        raise RuntimeError(f"Downloaded JAR is corrupted: {e}") from e

    try:
        proc = subprocess.run(
            ["java", "-jar", str(jar_path), "--version"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("Downloaded Morphe Desktop JAR timed out during --version verification.") from e
    except FileNotFoundError as e:
        raise RuntimeError("Java runtime not found; cannot verify Morphe Desktop JAR.") from e

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip() or f"exit code {proc.returncode}"
        raise RuntimeError(f"Downloaded Morphe Desktop JAR failed verification: {detail}")


def _prune_previous_jars(keep_path: Path) -> list[str]:
    """Deletes previous morphe-desktop-*.jar files in tools/, preserving keep_path."""
    removed: list[str] = []
    keep_resolved = keep_path.resolve()
    if not TOOLS_DIR.is_dir():
        return removed

    for item in TOOLS_DIR.glob("morphe-desktop-*.jar"):
        if not item.is_file():
            continue
        try:
            if item.resolve() == keep_resolved:
                continue
            item.unlink(missing_ok=True)
            removed.append(item.name)
        except OSError as e:
            logger.warning(f"Could not delete previous Morphe JAR {item.name}: {e}")
    return removed


def install_morphe_update() -> dict[str, Any]:
    """
    Downloads the latest stable Morphe Desktop JAR, verifies it, atomically updates
    tools/morphe.jar, and deletes previous morphe-desktop-*.jar files.
    """
    if not _install_lock.acquire(blocking=False):
        raise RuntimeError("A Morphe Desktop update is already in progress.")

    tmp_path: Path | None = None
    tmp_symlink: Path | None = None

    try:
        active_lock = mutex.get_active_lock()
        if active_lock is not None:
            raise RuntimeError("Cannot update Morphe Desktop while a pipeline run is active.")

        info = check_morphe_updates(force=False)
        if info.get("error"):
            raise RuntimeError(str(info["error"]))

        if info.get("update_available") is not True:
            return {
                "status": "up_to_date",
                "message": f"Morphe Desktop is already up to date ({info.get('current_tag')}).",
                "version_info": info,
                "removed_jars": [],
            }

        asset_url = info.get("asset_url")
        asset_name = info.get("asset_name")
        if not asset_url or not asset_name:
            raise RuntimeError("Latest Morphe Desktop release does not include a downloadable .jar asset.")

        safe_name = Path(str(asset_name)).name
        if not safe_name.lower().endswith(".jar"):
            raise RuntimeError(f"Unexpected asset filename '{safe_name}'.")

        TOOLS_DIR.mkdir(parents=True, exist_ok=True)
        dest_path = TOOLS_DIR / safe_name
        tmp_path = TOOLS_DIR / f".{safe_name}.tmp"
        tmp_symlink = TOOLS_DIR / ".morphe.jar.tmp"

        headers: dict[str, str] = {"User-Agent": "AutoMorph-MorpheUpdater"}
        github_token = os.getenv("GITHUB_TOKEN")
        if github_token and github_token.strip():
            headers["Authorization"] = f"Bearer {github_token.strip()}"

        _ensure_proxy_configured()
        logger.info(f"Downloading Morphe Desktop asset: {safe_name} from {asset_url}")
        with requests.get(str(asset_url), headers=headers, stream=True, timeout=DOWNLOAD_TIMEOUT_SECONDS) as res:
            res.raise_for_status()
            with tmp_path.open("wb") as f:
                for chunk in res.iter_content(chunk_size=131072):
                    if chunk:
                        f.write(chunk)

        _verify_jar_candidate(tmp_path)

        # Re-check active lock right before swapping so we don't swap mid-run
        if mutex.get_active_lock() is not None:
            raise RuntimeError("Cannot swap Morphe Desktop JAR while a pipeline run is active.")

        tmp_path.replace(dest_path)
        tmp_path = None

        tmp_symlink.unlink(missing_ok=True)
        tmp_symlink.symlink_to(dest_path.name)
        os.replace(tmp_symlink, MORPHE_SYMLINK)
        tmp_symlink = None

        removed_jars = _prune_previous_jars(dest_path)

        reset_cache()
        try:
            import json as _json
            import sys as _sys
            scripts_dir = str(ROOT_DIR / "scripts")
            if scripts_dir not in _sys.path:
                _sys.path.insert(0, scripts_dir)
            import morphe_cli as _morphe_cli
            _morphe_cli.reset_cache()
            state_file = ROOT_DIR / "tools" / "automorph-data" / "state" / "morphe_cli.json"
            state_file.parent.mkdir(parents=True, exist_ok=True)
            ver_clean = (_extract_version_from_filename(dest_path.name) or _extract_version_from_manifest(dest_path) or "").lstrip("v")
            if ver_clean:
                state_file.write_text(
                    _json.dumps({
                        "version": ver_clean,
                        "tag_name": f"v{ver_clean}",
                        "asset_name": dest_path.name,
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    }, indent=2),
                    encoding="utf-8",
                )
        except Exception:
            pass
        refreshed = check_morphe_updates(force=False)
        logger.info(
            f"Updated Morphe Desktop to {refreshed.get('current_tag')} ({dest_path.name}); "
            f"removed previous JARs: {removed_jars or 'none'}"
        )

        return {
            "status": "updated",
            "message": f"Updated Morphe Desktop to {refreshed.get('current_tag')}.",
            "version_info": refreshed,
            "removed_jars": removed_jars,
        }
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        if tmp_symlink is not None:
            tmp_symlink.unlink(missing_ok=True)
        _install_lock.release()
