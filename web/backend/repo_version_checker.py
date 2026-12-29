"""
Patch Repository Version Checker for AutoMorph Web Portal.

Inspects locally cached .mpp/.jar patch bundles on disk and queries GitHub/GitLab
Releases API for both stable ('latest') and pre-release ('pre-release') versions.
Supports per-repo ETag caching, 30-minute TTL, 60-second force-refresh cooldown,
and optional GITHUB_TOKEN authentication.
"""

from __future__ import annotations

import concurrent.futures
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import threading
import time
from typing import Any
import urllib.parse

import requests

from . import config_manager, options_manager

logger = logging.getLogger("automorph.repo_versions")

PROJECT_ROOT = Path(os.getenv("AUTOMORPH_ROOT", Path(__file__).resolve().parent.parent.parent))
PATCHES_CACHE_DIR = PROJECT_ROOT / "tools" / "morphe-data" / "patches"
REPO_VERSIONS_JSON = PROJECT_ROOT / "tools" / "automorph-data" / "state" / "repo_versions.json"

CACHE_TTL_SECONDS = 1800.0  # 30 minutes
FORCE_COOLDOWN_SECONDS = 60.0  # 60s cooldown for manual 'Check Updates'
REQUEST_TIMEOUT_SECONDS = 6.0

_BUNDLE_FILENAME_RE = re.compile(r"^(\d+(?:\.\d+)*)_(latest|pre-release)_(.+\.(?:mpp|jar))$")

_cache_lock = threading.Lock()
_cache: dict[str, Any] = {
    "last_check_time": 0.0,
    "checked_at": None,
    "repos": {},  # normalized_url -> cached upstream payload
}


def reset_cache() -> None:
    """Clears the in-memory repo version cache (primarily for testing)."""
    with _cache_lock:
        _cache["last_check_time"] = 0.0
        _cache["checked_at"] = None
        _cache["repos"] = {}


def normalize_repo_url(url: str) -> str:
    """Normalizes a Git repository URL by trimming whitespace, quotes, trailing slashes, and .git."""
    cleaned = str(url or "").strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ("'", '"'):
        cleaned = cleaned[1:-1].strip()
    cleaned = cleaned.rstrip("/")
    if cleaned.endswith(".git"):
        cleaned = cleaned[:-4]
    return cleaned


def parse_repo_url(repo_url: str) -> dict[str, str] | None:
    """Extracts host ('github' | 'gitlab'), owner, and repo_name from a repository URL."""
    norm = normalize_repo_url(repo_url)
    if not norm:
        return None

    parsed = urllib.parse.urlparse(norm)
    netloc = parsed.netloc.lower()
    path_parts = [p for p in parsed.path.split("/") if p]

    if "github.com" in netloc and len(path_parts) >= 2:
        return {
            "host": "github",
            "owner": path_parts[0],
            "repo_name": path_parts[1],
            "slug": f"{path_parts[0]}/{path_parts[1]}",
            "normalized_url": f"https://github.com/{path_parts[0]}/{path_parts[1]}",
        }

    if "gitlab.com" in netloc and len(path_parts) >= 2:
        owner = "/".join(path_parts[:-1])
        repo_name = path_parts[-1]
        return {
            "host": "gitlab",
            "owner": owner,
            "repo_name": repo_name,
            "slug": f"{owner}/{repo_name}",
            "normalized_url": f"https://gitlab.com/{owner}/{repo_name}",
        }

    owner, repo_name = options_manager.extract_repo_info(norm)
    return {
        "host": "unknown",
        "owner": owner,
        "repo_name": repo_name,
        "slug": f"{owner}/{repo_name}",
        "normalized_url": norm,
    }


def _parse_version_tuple(ver_str: str | None) -> tuple[int, ...]:
    """Converts a version or tag string into a comparable tuple of integers."""
    if not ver_str:
        return ()
    digits = re.findall(r"\d+", str(ver_str))
    return tuple(int(d) for d in digits)


def _compare_versions(disk_ver: str | None, upstream_ver: str | None) -> bool | None:
    """
    Returns True if upstream_ver > disk_ver, False if up to date,
    or None if either version cannot be compared.
    """
    if not disk_ver or not upstream_ver:
        return None

    disk_tup = _parse_version_tuple(disk_ver)
    up_tup = _parse_version_tuple(upstream_ver)
    if not disk_tup or not up_tup:
        return upstream_ver.strip().lstrip("v") != disk_ver.strip().lstrip("v")

    max_len = max(len(disk_tup), len(up_tup))
    disk_padded = disk_tup + (0,) * (max_len - len(disk_tup))
    up_padded = up_tup + (0,) * (max_len - len(up_tup))
    return up_padded > disk_padded


def _find_repo_cache_dir(owner: str, repo_name: str) -> Path | None:
    """Finds the cached patches directory for owner/repo_name (case-insensitive fallback on Linux)."""
    if not PATCHES_CACHE_DIR.is_dir():
        return None

    owner_slug = owner.replace("/", "-")
    direct = PATCHES_CACHE_DIR / f"{owner_slug}-{repo_name}"
    if direct.is_dir():
        return direct

    target_lower = f"{owner_slug}-{repo_name}".lower()
    for entry in PATCHES_CACHE_DIR.iterdir():
        if entry.is_dir() and entry.name.lower() == target_lower:
            return entry
    return None


def get_disk_versions_for_repo(owner: str, repo_name: str) -> dict[str, dict[str, Any]]:
    """
    Inspects locally cached .mpp/.jar files in tools/morphe-data/patches/<owner>-<repo_name>/
    and returns per-channel version metadata for 'latest' and 'pre-release'.
    """
    channels: dict[str, dict[str, Any]] = {
        "latest": {"version": None, "filename": None, "cached": False},
        "pre-release": {"version": None, "filename": None, "cached": False},
    }

    repo_dir = _find_repo_cache_dir(owner, repo_name)
    if not repo_dir:
        return channels

    best_tuples: dict[str, tuple[int, ...]] = {}
    for item in repo_dir.iterdir():
        if not item.is_file():
            continue
        match = _BUNDLE_FILENAME_RE.match(item.name)
        if not match:
            continue
        ver_str, ch, _ = match.groups()
        ver_tup = _parse_version_tuple(ver_str)
        if ch not in best_tuples or ver_tup > best_tuples[ch]:
            best_tuples[ch] = ver_tup
            channels[ch] = {
                "version": ver_str,
                "filename": item.name,
                "cached": True,
            }

    return channels


def _collect_configured_repos() -> list[dict[str, Any]]:
    """
    Collects all unique repositories from config.yaml (`patch_repos` and `packages[].repos`),
    preserving their display URL and which channels configured apps subscribe to.
    """
    discovered: dict[str, dict[str, Any]] = {}

    def _ensure_entry(raw_url: str) -> dict[str, Any] | None:
        trimmed = str(raw_url or "").strip()
        if not trimmed:
            return None
        parsed = parse_repo_url(trimmed)
        if not parsed:
            return None
        key = parsed["normalized_url"].lower()
        if key not in discovered:
            discovered[key] = {
                "raw_urls": [trimmed],
                "primary_url": trimmed,
                "parsed": parsed,
                "apps_by_channel": {"latest": [], "pre-release": []},
            }
        elif trimmed not in discovered[key]["raw_urls"]:
            discovered[key]["raw_urls"].append(trimmed)
        return discovered[key]

    try:
        for repo_url in config_manager.get_patch_repos():
            _ensure_entry(repo_url)
    except Exception as e:
        logger.debug(f"Could not read global patch_repos: {e}")

    try:
        for app in config_manager.get_apps_list():
            pkg = app.get("package") or app.get("package_name") or ""
            repo_channels = app.get("repo_channels") or {}
            for repo_url in app.get("repos") or []:
                entry = _ensure_entry(repo_url)
                if entry and pkg:
                    ch = "pre-release" if repo_channels.get(repo_url) == "pre-release" else "latest"
                    if pkg not in entry["apps_by_channel"][ch]:
                        entry["apps_by_channel"][ch].append(pkg)
    except Exception as e:
        logger.debug(f"Could not read configured apps for repo channels: {e}")

    return list(discovered.values())


def _extract_normalized_tag_version(tag_name: str) -> str:
    """Normalizes a release tag like 'v1.4.2' or 'v1.5.0-dev.1' to match .mpp filename versions."""
    digits = re.findall(r"\d+", str(tag_name or ""))
    if digits:
        return ".".join(digits)
    return str(tag_name or "").strip().lstrip("v").strip()


def _build_channel_release_info(release: dict[str, Any] | None, host: str) -> dict[str, Any] | None:
    if not isinstance(release, dict):
        return None
    tag_name = str(release.get("tag_name") or "").strip()
    if not tag_name:
        return None

    if host == "gitlab":
        links = release.get("_links") if isinstance(release.get("_links"), dict) else {}
        release_url = links.get("self")
        published_at = release.get("released_at") or release.get("created_at")
        is_prerelease = False
    else:
        release_url = release.get("html_url")
        published_at = release.get("published_at") or release.get("created_at")
        is_prerelease = bool(release.get("prerelease"))

    return {
        "version": _extract_normalized_tag_version(tag_name),
        "tag": tag_name,
        "name": str(release.get("name") or tag_name).strip(),
        "release_url": release_url,
        "published_at": published_at,
        "is_prerelease": is_prerelease,
    }


def _format_github_403_error(res: requests.Response, has_token: bool) -> str:
    """Builds a specific diagnostic message for GitHub HTTP 403 responses."""
    gh_message = ""
    try:
        body = res.json()
        if isinstance(body, dict):
            gh_message = str(body.get("message") or "").strip()
    except Exception:
        pass

    headers = getattr(res, "headers", None) or {}
    remaining = str(headers.get("X-RateLimit-Remaining", "")).strip()
    reset_ts = str(headers.get("X-RateLimit-Reset", "")).strip()
    reset_hint = ""
    if reset_ts.isdigit():
        try:
            reset_dt = datetime.fromtimestamp(int(reset_ts), tz=timezone.utc).astimezone()
            reset_hint = f" Resets at {reset_dt.strftime('%H:%M')}."
        except Exception:
            pass

    if remaining == "0" or "rate limit" in gh_message.lower():
        if has_token:
            return f"GitHub API rate limit exceeded for the configured GITHUB_TOKEN.{reset_hint}".strip()
        return f"GitHub API rate limit exceeded. Configure GITHUB_TOKEN in .env or try again later.{reset_hint}".strip()

    if gh_message:
        return f"GitHub returned HTTP 403 ({gh_message}) — please verify that this repository still exists and is accessible."
    return "GitHub returned HTTP 403 (Access Denied) — please verify that this repository still exists and is accessible."


def _fetch_upstream_repo(parsed: dict[str, str], cached_entry: dict[str, Any] | None) -> dict[str, Any]:
    """Queries GitHub or GitLab releases API for a single repo using optional ETag and GITHUB_TOKEN."""
    host = parsed["host"]
    owner = parsed["owner"]
    repo_name = parsed["repo_name"]
    now_iso = datetime.now(timezone.utc).isoformat()

    if host not in ("github", "gitlab"):
        return {
            "etag": None,
            "latest": None,
            "pre_release": None,
            "error": "Unsupported repository host (only GitHub and GitLab are supported).",
            "checked_at": now_iso,
        }

    headers: dict[str, str] = {
        "User-Agent": "AutoMorph-RepoChecker",
        "Accept": "application/vnd.github.v3+json" if host == "github" else "application/json",
    }
    has_token = False
    if host == "github":
        github_token = os.getenv("GITHUB_TOKEN")
        if github_token and github_token.strip():
            headers["Authorization"] = f"Bearer {github_token.strip()}"
            has_token = True

    if cached_entry and cached_entry.get("etag"):
        headers["If-None-Match"] = cached_entry["etag"]

    if host == "github":
        api_url = f"https://api.github.com/repos/{owner}/{repo_name}/releases"
        params: dict[str, Any] | None = {"per_page": 10}
    else:
        project_path = urllib.parse.quote(f"{owner}/{repo_name}", safe="")
        api_url = f"https://gitlab.com/api/v4/projects/{project_path}/releases"
        params = None

    try:
        res = requests.get(api_url, params=params, headers=headers, timeout=REQUEST_TIMEOUT_SECONDS)

        if res.status_code == 304 and cached_entry is not None:
            reused = dict(cached_entry)
            reused["checked_at"] = now_iso
            reused["error"] = None
            return reused

        if res.status_code == 403:
            err_msg = (
                _format_github_403_error(res, has_token)
                if host == "github"
                else "GitLab returned HTTP 403 (Access Denied) — please verify that this repository still exists and is accessible."
            )
            return {
                "etag": cached_entry.get("etag") if cached_entry else None,
                "latest": cached_entry.get("latest") if cached_entry else None,
                "pre_release": cached_entry.get("pre_release") if cached_entry else None,
                "error": err_msg,
                "checked_at": now_iso,
            }

        if res.status_code == 451 and host == "github":
            return {
                "etag": None,
                "latest": None,
                "pre_release": None,
                "error": "GitHub returned HTTP 451 — this repository has been blocked or removed.",
                "checked_at": now_iso,
            }

        if res.status_code == 404:
            return {
                "etag": None,
                "latest": None,
                "pre_release": None,
                "error": f"Repository or releases not found ({owner}/{repo_name}).",
                "checked_at": now_iso,
            }

        res.raise_for_status()
        releases = res.json()
        etag = res.headers.get("ETag")

        if not isinstance(releases, list) or not releases:
            return {
                "etag": etag,
                "latest": None,
                "pre_release": None,
                "error": None,
                "checked_at": now_iso,
            }

        if host == "github":
            non_draft = [r for r in releases if isinstance(r, dict) and not r.get("draft")]
            latest_any = non_draft[0] if non_draft else None
            latest_stable = next((r for r in non_draft if not r.get("prerelease")), None)

            # Fallback if the newest 10 releases are all pre-releases
            if latest_stable is None and len(releases) >= 10:
                try:
                    stable_res = requests.get(
                        f"https://api.github.com/repos/{owner}/{repo_name}/releases/latest",
                        headers={k: v for k, v in headers.items() if k != "If-None-Match"},
                        timeout=REQUEST_TIMEOUT_SECONDS,
                    )
                    if stable_res.status_code == 200:
                        stable_json = stable_res.json()
                        if isinstance(stable_json, dict) and not stable_json.get("draft"):
                            latest_stable = stable_json
                except requests.RequestException:
                    pass
        else:
            valid_gl = [r for r in releases if isinstance(r, dict)]
            latest_any = valid_gl[0] if valid_gl else None
            latest_stable = latest_any

        return {
            "etag": etag,
            "latest": _build_channel_release_info(latest_stable, host),
            "pre_release": _build_channel_release_info(latest_any, host),
            "error": None,
            "checked_at": now_iso,
        }

    except requests.RequestException as e:
        logger.warning(f"Network error checking releases for {owner}/{repo_name}: {e}")
        return {
            "etag": cached_entry.get("etag") if cached_entry else None,
            "latest": cached_entry.get("latest") if cached_entry else None,
            "pre_release": cached_entry.get("pre_release") if cached_entry else None,
            "error": f"Could not reach {host.capitalize()} API: {e}",
            "checked_at": now_iso,
        }
    except Exception as e:
        logger.exception(f"Unexpected error checking releases for {owner}/{repo_name}")
        return {
            "etag": cached_entry.get("etag") if cached_entry else None,
            "latest": cached_entry.get("latest") if cached_entry else None,
            "pre_release": cached_entry.get("pre_release") if cached_entry else None,
            "error": f"Unexpected error: {e}",
            "checked_at": now_iso,
        }


def _build_channel_view(
    disk_info: dict[str, Any],
    upstream_info: dict[str, Any] | None,
    upstream_error: str | None,
) -> dict[str, Any]:
    disk_ver = disk_info.get("version")
    disk_cached = bool(disk_info.get("cached"))
    up_ver = upstream_info.get("version") if upstream_info else None
    up_tag = upstream_info.get("tag") if upstream_info else None
    rel_url = upstream_info.get("release_url") if upstream_info else None
    published_at = upstream_info.get("published_at") if upstream_info else None
    is_prerelease = bool(upstream_info.get("is_prerelease")) if upstream_info else False

    if not disk_cached:
        update_available = None
        status = "not_cached"
    elif upstream_info is None:
        update_available = None
        status = "error" if upstream_error else "unknown"
    else:
        cmp_result = _compare_versions(disk_ver, up_ver)
        update_available = cmp_result
        if cmp_result is True:
            status = "update_available"
        elif cmp_result is False:
            status = "up_to_date"
        else:
            status = "unknown"

    return {
        "disk_version": disk_ver,
        "disk_filename": disk_info.get("filename"),
        "cached_on_disk": disk_cached,
        "upstream_version": up_ver,
        "upstream_tag": up_tag,
        "release_url": rel_url,
        "published_at": published_at,
        "is_prerelease": is_prerelease,
        "update_available": update_available,
        "status": status,
    }


def _disk_versions_ahead_of_cache(
    parsed: dict[str, str],
    cached_entry: dict[str, Any] | None,
) -> tuple[bool, dict[str, str | None]]:
    """
    Returns (should_refresh, disk_snapshot) when a locally cached bundle version
    is newer than the cached upstream release and we have not yet re-checked
    upstream for this exact disk version snapshot.
    """
    disk_channels = get_disk_versions_for_repo(parsed["owner"], parsed["repo_name"])
    disk_snapshot: dict[str, str | None] = {
        "latest": disk_channels["latest"].get("version"),
        "pre-release": disk_channels["pre-release"].get("version"),
    }

    if not cached_entry:
        return True, disk_snapshot

    if cached_entry.get("_checked_disk_versions") == disk_snapshot:
        return False, disk_snapshot

    for disk_ch, up_key in (("latest", "latest"), ("pre-release", "pre_release")):
        disk_ver = disk_snapshot.get(disk_ch)
        up_info = cached_entry.get(up_key)
        up_ver = up_info.get("version") if isinstance(up_info, dict) else None
        if disk_ver and up_ver and _compare_versions(up_ver, disk_ver) is True:
            return True, disk_snapshot

    return False, disk_snapshot


def check_repo_versions(force: bool = False) -> dict[str, Any]:
    """
    Returns on-disk and upstream (stable + pre-release) versions for all configured
    patch repositories, using a 30-minute TTL cache and ETag validation.
    Automatically re-fetches a repo if its on-disk bundle is ahead of the cached
    upstream version (e.g., after a pipeline run or options fetch).
    """
    now = time.time()
    configured = _collect_configured_repos()

    with _cache_lock:
        time_since_last = now - _cache["last_check_time"]
        cached_repos = dict(_cache["repos"])
        last_checked_at = _cache["checked_at"]

    all_present_in_cache = all(
        item["parsed"]["normalized_url"].lower() in cached_repos
        for item in configured
    )

    if force and all_present_in_cache and _cache["last_check_time"] > 0 and time_since_last < FORCE_COOLDOWN_SECONDS:
        remaining = max(1, int(FORCE_COOLDOWN_SECONDS - time_since_last))
        return _assemble_response(
            configured=configured,
            upstream_by_key=cached_repos,
            checked_at=last_checked_at or datetime.now(timezone.utc).isoformat(),
            cached=True,
            cooldown=True,
            cooldown_remaining=remaining,
        )

    cache_expired = (_cache["last_check_time"] == 0.0) or (time_since_last >= CACHE_TTL_SECONDS)

    stale_disk_ahead_keys: set[str] = set()
    disk_snapshots: dict[str, dict[str, str | None]] = {}
    for item in configured:
        key = item["parsed"]["normalized_url"].lower()
        should_refresh, snapshot = _disk_versions_ahead_of_cache(item["parsed"], cached_repos.get(key))
        disk_snapshots[key] = snapshot
        if should_refresh and key in cached_repos:
            stale_disk_ahead_keys.add(key)

    if not force and not cache_expired and all_present_in_cache and not stale_disk_ahead_keys:
        return _assemble_response(
            configured=configured,
            upstream_by_key=cached_repos,
            checked_at=last_checked_at or datetime.now(timezone.utc).isoformat(),
            cached=True,
            cooldown=False,
            cooldown_remaining=0,
        )

    # Fetch all configured repos if force or TTL expired; otherwise only fetch newly added
    # repos or repos whose on-disk bundle is newer than the cached upstream version.
    to_fetch = (
        configured
        if (force or cache_expired)
        else [
            item for item in configured
            if (k := item["parsed"]["normalized_url"].lower()) not in cached_repos or k in stale_disk_ahead_keys
        ]
    )

    updated_upstream = dict(cached_repos)
    if to_fetch:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            future_map = {
                pool.submit(
                    _fetch_upstream_repo,
                    item["parsed"],
                    cached_repos.get(item["parsed"]["normalized_url"].lower()),
                ): item["parsed"]["normalized_url"].lower()
                for item in to_fetch
            }
            for fut in concurrent.futures.as_completed(future_map):
                key = future_map[fut]
                try:
                    fetched = fut.result()
                except Exception as e:
                    fetched = {
                        "etag": None,
                        "latest": None,
                        "pre_release": None,
                        "error": str(e),
                        "checked_at": datetime.now(timezone.utc).isoformat(),
                    }
                fetched["_checked_disk_versions"] = disk_snapshots.get(key, {})
                updated_upstream[key] = fetched

    now_iso = datetime.now(timezone.utc).isoformat()
    with _cache_lock:
        if force or cache_expired:
            _cache["last_check_time"] = now
            _cache["checked_at"] = now_iso
        elif not _cache["checked_at"]:
            _cache["checked_at"] = now_iso
        _cache["repos"] = updated_upstream
        effective_checked_at = _cache["checked_at"] or now_iso

    return _assemble_response(
        configured=configured,
        upstream_by_key=updated_upstream,
        checked_at=effective_checked_at,
        cached=False,
        cooldown=False,
        cooldown_remaining=0,
    )


def _assemble_response(
    configured: list[dict[str, Any]],
    upstream_by_key: dict[str, dict[str, Any]],
    checked_at: str,
    cached: bool,
    cooldown: bool,
    cooldown_remaining: int,
) -> dict[str, Any]:
    repos_payload: dict[str, dict[str, Any]] = {}
    updates_count = 0
    errors_count = 0

    for item in configured:
        parsed = item["parsed"]
        key = parsed["normalized_url"].lower()
        primary_url = item["primary_url"]
        apps_by_channel = item["apps_by_channel"]

        active_channels = [ch for ch in ("latest", "pre-release") if apps_by_channel.get(ch)]
        disk_channels = get_disk_versions_for_repo(parsed["owner"], parsed["repo_name"])
        upstream = upstream_by_key.get(key, {})
        upstream_err = upstream.get("error")

        latest_view = _build_channel_view(disk_channels["latest"], upstream.get("latest"), upstream_err)
        pre_view = _build_channel_view(disk_channels["pre-release"], upstream.get("pre_release"), upstream_err)

        channels_map = {
            "latest": latest_view,
            "pre-release": pre_view,
        }

        # Badge/summary counts updates on active channels (or 'latest' if no app references the repo yet)
        channels_to_alert = active_channels or ["latest"]
        has_update = any(channels_map[ch]["update_available"] is True for ch in channels_to_alert)
        any_channel_update = any(v["update_available"] is True for v in channels_map.values())

        if has_update:
            updates_count += 1
        if upstream_err:
            errors_count += 1

        repos_payload[primary_url] = {
            "url": primary_url,
            "normalized_url": parsed["normalized_url"],
            "slug": parsed["slug"],
            "owner": parsed["owner"],
            "repo_name": parsed["repo_name"],
            "host": parsed["host"],
            "raw_urls": item["raw_urls"],
            "active_channels": active_channels,
            "apps_by_channel": apps_by_channel,
            "channels": channels_map,
            "has_update": has_update,
            "any_channel_update": any_channel_update,
            "error": upstream_err,
            "checked_at": upstream.get("checked_at") or checked_at,
        }

    return {
        "repos": repos_payload,
        "summary": {
            "total_repos": len(repos_payload),
            "updates_available": updates_count,
            "updatable_channels": sum(
                1
                for repo_info in repos_payload.values()
                for ch_info in repo_info.get("channels", {}).values()
                if ch_info.get("update_available") is True
            ),
            "errors": errors_count,
        },
        "checked_at": checked_at,
        "cached": cached,
        "cooldown": cooldown,
        "cooldown_remaining": cooldown_remaining,
    }


def _update_repo_versions_state(repo_url: str, channel: str, ver_digits: list[str]) -> None:
    """Updates tools/automorph-data/state/repo_versions.json for the downloaded repo/channel."""
    if not ver_digits:
        return

    data: dict[str, Any] = {}
    if REPO_VERSIONS_JSON.is_file():
        try:
            with REPO_VERSIONS_JSON.open("r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                data = {k: v for k, v in loaded.items() if isinstance(v, dict)}
        except (OSError, json.JSONDecodeError):
            data = {}

    REPO_VERSIONS_JSON.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(data.get(repo_url), dict):
        data[repo_url] = {}
    data[repo_url][channel] = ver_digits

    tmp_json = REPO_VERSIONS_JSON.with_suffix(".tmp")
    with tmp_json.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    tmp_json.replace(REPO_VERSIONS_JSON)


def _prune_old_bundles(target_dir: Path, keep_path: Path, channel: str) -> None:
    channel_pattern = re.compile(rf"^\d+(?:\.\d+)*_{re.escape(channel)}_.+\.(?:mpp|jar)$")
    legacy_pattern = re.compile(r"^v?\d+(?:\.\d+)*__.*\.mpp$")
    for item in target_dir.iterdir():
        if item.is_file() and item != keep_path and (channel_pattern.match(item.name) or legacy_pattern.match(item.name)):
            item.unlink(missing_ok=True)


def _download_gitlab_bundle(owner: str, repo_name: str, channel: str) -> Path:
    project_path = urllib.parse.quote(f"{owner}/{repo_name}", safe="")
    res = requests.get(
        f"https://gitlab.com/api/v4/projects/{project_path}/releases",
        headers={"User-Agent": "AutoMorph-RepoDownloader", "Accept": "application/json"},
        timeout=15,
    )
    res.raise_for_status()
    releases = res.json()
    if not isinstance(releases, list) or not releases:
        raise RuntimeError(f"No releases found for GitLab repository {owner}/{repo_name}.")

    tag_name = str(releases[0].get("tag_name") or "").strip()
    links = (releases[0].get("assets") or {}).get("links") or []
    asset = next((a for a in links if str(a.get("name", "")).endswith(".mpp")), None) or next(
        (a for a in links if str(a.get("name", "")).endswith(".jar") and "patch" in str(a.get("name", "")).lower()),
        None,
    )
    dl_url = (asset.get("direct_asset_url") or asset.get("url")) if isinstance(asset, dict) else None
    if not asset or not dl_url:
        raise RuntimeError(f"No .mpp or patch .jar asset found in GitLab release '{tag_name}'.")

    ver_id = ".".join(re.findall(r"\d+", tag_name)) or tag_name.lstrip("v").strip()
    target_dir = PATCHES_CACHE_DIR / f"{owner.replace('/', '-')}-{repo_name}"
    target_dir.mkdir(parents=True, exist_ok=True)
    dest_path = target_dir / f"{ver_id}_{channel}_{asset['name']}"
    tmp_path = dest_path.with_suffix(".tmp")
    try:
        with requests.get(str(dl_url), headers={"User-Agent": "AutoMorph-RepoDownloader"}, stream=True, timeout=90) as r:
            r.raise_for_status()
            with tmp_path.open("wb") as f:
                for chunk in r.iter_content(chunk_size=131072):
                    if chunk:
                        f.write(chunk)
        tmp_path.replace(dest_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    _prune_old_bundles(target_dir, dest_path, channel)
    return dest_path


def download_repo_bundle(repo_url: str, channel: str = "latest") -> dict[str, Any]:
    """Downloads the latest .mpp/.jar release bundle for a repo/channel and updates repo_versions.json."""
    norm_channel = "pre-release" if channel == "pre-release" else "latest"
    parsed = parse_repo_url(repo_url)
    if not parsed:
        raise ValueError(f"Invalid repository URL: '{repo_url}'")

    host, owner, repo_name = parsed["host"], parsed["owner"], parsed["repo_name"]
    if host == "github":
        dest_path = options_manager.download_repo_mpp(owner, repo_name, channel=norm_channel)
        if not dest_path:
            raise RuntimeError(f"Failed downloading {norm_channel} bundle for {owner}/{repo_name}.")
    elif host == "gitlab":
        dest_path = _download_gitlab_bundle(owner, repo_name, norm_channel)
    else:
        raise ValueError(f"Unsupported repository host for '{owner}/{repo_name}'.")

    ver_id = dest_path.name.split("_", 1)[0]
    _update_repo_versions_state(repo_url.strip(), norm_channel, re.findall(r"\d+", ver_id))
    with _cache_lock:
        _cache["repos"].pop(parsed["normalized_url"].lower(), None)
    return {
        "success": True,
        "repo_url": repo_url.strip(),
        "channel": norm_channel,
        "version": ver_id,
        "filename": dest_path.name,
    }


def download_all_repo_updates() -> dict[str, Any]:
    """
    Downloads all cached repo/channel bundles that currently have an upstream update available.
    """
    current = check_repo_versions(force=False)
    pending: list[tuple[str, str]] = []
    for repo_url, repo_info in (current.get("repos") or {}).items():
        channels = repo_info.get("channels") or {}
        for ch_key in ("latest", "pre-release"):
            ch_info = channels.get(ch_key) or {}
            if ch_info.get("update_available") is True:
                pending.append((repo_url, ch_key))

    updated: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []

    for repo_url, ch_key in pending:
        try:
            res = download_repo_bundle(repo_url, ch_key)
            updated.append(res)
        except Exception as e:
            logger.warning(f"Failed updating {repo_url} ({ch_key}): {e}")
            failed.append({"repo_url": repo_url, "channel": ch_key, "error": str(e)})

    refreshed = check_repo_versions(force=False)
    return {
        "status": "success" if not failed else ("partial" if updated else "failed"),
        "updated": updated,
        "failed": failed,
        "versions": refreshed,
    }
