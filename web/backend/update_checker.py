"""
AutoMorph Update Checker for the Web Portal.

- 'dev' channel: tracks completed, successful GitHub Actions runs of
  docker-publish.yaml on the 'dev' branch (the builds that push :dev to GHCR),
  comparing commit SHAs and GitHub Actions run numbers.
- 'main' channel: tracks published stable GitHub Releases (prerelease == False).

Supports ETag caching, thread-safe in-memory caching, and 60s force cooldown.
"""

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import threading
import time
from typing import Any

import requests

logger = logging.getLogger("automorph.update_checker")

# Root directory of the repository/container
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
VERSION_FILE = ROOT_DIR / "web" / "version.json"

DEFAULT_REPO = "holjab/automorph"
DOCKER_WORKFLOW_FILE = "docker-publish.yaml"
ALLOWED_DEV_EVENTS = {"push", "workflow_dispatch"}
IN_PROGRESS_STATUSES = {"queued", "in_progress", "waiting", "requested", "pending"}
PLACEHOLDER_VERSIONS = {"0.01", "unknown"}
MAX_COMMIT_NOTES = 20

CACHE_TTL_SECONDS = 1800.0  # 30 minutes for automatic background checks
FORCE_COOLDOWN_SECONDS = 60.0  # 60s cooldown for manual 'Check Again' button
REQUEST_TIMEOUT_SECONDS = 6.0

# Global in-memory cache guarded by a lock
_cache_lock = threading.Lock()
_cache: dict[str, Any] = {
    "key": None,
    "data": None,
    "etag": None,
    "last_check_time": 0.0,
}


def reset_cache() -> None:
    """Clears the in-memory update check cache."""
    with _cache_lock:
        _cache["key"] = None
        _cache["data"] = None
        _cache["etag"] = None
        _cache["last_check_time"] = 0.0


def parse_semver(ver_str: str) -> tuple[int, int, int, int, int]:
    """
    Parses semantic version strings like 'v1.2.3', '0.01', '1.0.0-dev.1', 'v0.3.2-beta-3'.
    Returns a sortable tuple: (major, minor, patch, is_stable, prerelease_build_num).
    """
    if not ver_str:
        return (0, 0, 0, 0, 0)

    clean = str(ver_str).strip().lstrip("v").strip()
    match = re.match(
        r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([a-zA-Z0-9.-]+))?",
        clean,
    )
    if not match:
        return (0, 0, 0, 0, 0)

    major = int(match.group(1) or 0)
    minor = int(match.group(2) or 0)
    patch = int(match.group(3) or 0)
    prerelease_str = match.group(4) or ""

    # In semver, full release > prerelease of same numbers (e.g. 1.0.0 > 1.0.0-dev.1)
    is_stable = 1 if not prerelease_str else 0

    # Extract build number from prerelease (e.g. dev.1 -> 1, beta-3 -> 3)
    pre_num = 0
    if prerelease_str:
        num_match = re.search(r"(\d+)", prerelease_str)
        if num_match:
            pre_num = int(num_match.group(1))

    return (major, minor, patch, is_stable, pre_num)


def _parse_run_number(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        num = int(str(raw).strip())
        return num if num > 0 else None
    except (ValueError, TypeError):
        return None


def _extract_run_number_from_version(version: str, tag: str, branch: str) -> int | None:
    """Extracts run_number from CI branch version strings like '0.128' when tag == branch."""
    if not version or tag.lower() != branch.lower():
        return None
    match = re.match(r"^0\.(\d+)$", version.strip())
    if not match:
        return None
    # Ignore placeholder '0.01'
    if version.strip() == "0.01":
        return None
    return int(match.group(1))


def get_local_version_metadata() -> dict[str, Any]:
    """
    Reads local web/version.json.
    Extracts version, tag, branch, commit, short_commit, run_number, and build date.
    """
    if not VERSION_FILE.is_file():
        return {
            "valid": False,
            "version": os.getenv("APP_VERSION", "0.01"),
            "tag": "v0.01",
            "branch": os.getenv("UPDATE_CHANNEL", "dev"),
            "commit": "",
            "short_commit": "",
            "run_number": None,
            "built_at": None,
        }

    try:
        with VERSION_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)

        branch = str(data.get("branch") or os.getenv("UPDATE_CHANNEL", "dev")).strip()
        version = str(data.get("version") or "0.01").strip()
        tag = str(data.get("tag") or f"v{version}").strip()
        commit = str(data.get("commit") or "").strip()
        run_number = _parse_run_number(data.get("run_number"))
        if run_number is None:
            run_number = _extract_run_number_from_version(version, tag, branch)

        return {
            "valid": True,
            "branch": branch,
            "version": version,
            "tag": tag,
            "commit": commit,
            "short_commit": commit[:7] if commit else "",
            "run_number": run_number,
            "built_at": data.get("built_at"),
        }
    except Exception as e:
        logger.warning(f"Failed to read local version.json: {e}")
        return {
            "valid": False,
            "version": "0.01",
            "tag": "v0.01",
            "branch": os.getenv("UPDATE_CHANNEL", "dev"),
            "commit": "",
            "short_commit": "",
            "run_number": None,
            "built_at": None,
        }


def _build_github_headers(etag: str | None = None) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "AutoMorph-UpdateChecker",
    }
    github_token = os.getenv("GITHUB_TOKEN")
    if github_token:
        headers["Authorization"] = f"Bearer {github_token.strip()}"
    if etag:
        headers["If-None-Match"] = etag
    return headers


def _make_error_result(
    local_info: dict[str, Any],
    error_msg: str,
    channel_type: str,
) -> dict[str, Any]:
    return {
        "update_available": None,
        "status": "error",
        "channel_type": channel_type,
        "branch": local_info.get("branch") or "dev",
        "is_prerelease": False,
        "current_version": local_info.get("version") or "0.01",
        "current_tag": local_info.get("tag") or "v0.01",
        "current_commit": local_info.get("short_commit") or "",
        "current_run_number": local_info.get("run_number"),
        "latest_commit": None,
        "latest_run_number": None,
        "ahead_by": None,
        "build_in_progress": False,
        "error": error_msg,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "cached": False,
        "cooldown": False,
        "cooldown_remaining": 0,
    }


def _commits_match(local_commit: str, remote_commit: str) -> bool:
    local_clean = local_commit.strip().lower()
    remote_clean = remote_commit.strip().lower()
    if not local_clean or not remote_clean:
        return False
    if local_clean == remote_clean:
        return True
    if len(local_clean) >= 7 and remote_clean.startswith(local_clean):
        return True
    if len(remote_clean) >= 7 and local_clean.startswith(remote_clean):
        return True
    return False


def _compare_commits(
    repo: str,
    headers: dict[str, str],
    base_ref: str,
    head_ref: str,
) -> dict[str, Any] | None:
    """
    Compares two refs/commits via GitHub Compare API.
    Returns parsed JSON dict on HTTP 200, or None on 404/error.
    """
    compare_url = f"https://api.github.com/repos/{repo}/compare/{base_ref}...{head_ref}"
    compare_headers = {k: v for k, v in headers.items() if k != "If-None-Match"}
    try:
        res = requests.get(compare_url, headers=compare_headers, timeout=REQUEST_TIMEOUT_SECONDS)
        if res.status_code != 200:
            logger.debug(f"GitHub compare {base_ref}...{head_ref} returned HTTP {res.status_code}")
            return None
        data = res.json()
        return data if isinstance(data, dict) else None
    except requests.RequestException as e:
        logger.debug(f"GitHub compare {base_ref}...{head_ref} failed: {e}")
        return None


def _format_commit_notes(commits: list[dict[str, Any]], fallback_message: str) -> str:
    """Formats commit list (newest first) into concise bullet lines."""
    lines: list[str] = []
    for c in reversed(commits):
        if not isinstance(c, dict):
            continue
        sha = str(c.get("sha") or "")[:7]
        msg = str((c.get("commit") or {}).get("message") or "").strip()
        subject = msg.splitlines()[0].strip() if msg else "No commit message"
        if sha:
            lines.append(f"• {sha} — {subject}")
        else:
            lines.append(f"• {subject}")

    if not lines:
        return fallback_message or "No commit message provided."

    if len(lines) > MAX_COMMIT_NOTES:
        extra = len(lines) - MAX_COMMIT_NOTES
        lines = lines[:MAX_COMMIT_NOTES]
        lines.append(f"… and {extra} more commit{'s' if extra != 1 else ''}")
    return "\n".join(lines)


def _is_successful_dev_run(run: dict[str, Any]) -> bool:
    if not isinstance(run, dict):
        return False
    if run.get("status") != "completed" or run.get("conclusion") != "success":
        return False
    if str(run.get("head_branch") or "").strip() != "dev":
        return False
    event = str(run.get("event") or "").strip()
    if event and event not in ALLOWED_DEV_EVENTS:
        return False
    return True


def _check_dev_workflow_updates(
    local_info: dict[str, Any],
    repo: str,
    headers: dict[str, str],
    cache_key: tuple[str, str, str],
    now: float,
) -> dict[str, Any]:
    branch = local_info.get("branch") or "dev"
    local_version = local_info.get("version") or "0.01"
    local_tag = local_info.get("tag") or "dev"
    local_commit = local_info.get("commit") or ""
    local_short_commit = local_info.get("short_commit") or ""
    local_run_number = local_info.get("run_number")
    local_built_at = local_info.get("built_at")

    url = f"https://api.github.com/repos/{repo}/actions/workflows/{DOCKER_WORKFLOW_FILE}/runs"
    params = {"branch": "dev", "per_page": 15}

    res = requests.get(url, params=params, headers=headers, timeout=REQUEST_TIMEOUT_SECONDS)

    # 304 Not Modified: reuse cached successful result with 0 quota cost
    if res.status_code == 304:
        with _cache_lock:
            cached_data = _cache["data"]
            if _cache["key"] == cache_key and cached_data is not None and cached_data.get("status") != "error":
                _cache["last_check_time"] = now
                cached_result = dict(cached_data)
                cached_result["cached"] = True
                cached_result["cooldown"] = False
                cached_result["cooldown_remaining"] = 0
                cached_result["checked_at"] = datetime.now(timezone.utc).isoformat()
                return cached_result

    if res.status_code == 403:
        logger.warning("GitHub API rate limit exceeded when checking dev workflow runs.")
        err_res = _make_error_result(
            local_info,
            "GitHub API rate limit exceeded. Please try again later.",
            channel_type="dev_build",
        )
        with _cache_lock:
            _cache["key"] = cache_key
            _cache["data"] = err_res
            _cache["etag"] = None
            _cache["last_check_time"] = now
        return err_res

    if res.status_code == 404:
        err_res = _make_error_result(
            local_info,
            f"Repository or workflow not found ({repo} / {DOCKER_WORKFLOW_FILE}). "
            "If private, ensure a valid GITHUB_TOKEN is configured in .env.",
            channel_type="dev_build",
        )
        with _cache_lock:
            _cache["key"] = cache_key
            _cache["data"] = err_res
            _cache["etag"] = None
            _cache["last_check_time"] = now
        return err_res

    res.raise_for_status()
    etag = res.headers.get("ETag")
    payload = res.json()
    runs = payload.get("workflow_runs") if isinstance(payload, dict) else []
    if not isinstance(runs, list):
        runs = []

    latest_success_run: dict[str, Any] | None = None
    build_in_progress = False

    for run in runs:
        if not isinstance(run, dict):
            continue
        event = str(run.get("event") or "").strip()
        if event and event not in ALLOWED_DEV_EVENTS:
            continue
        if str(run.get("head_branch") or "").strip() != "dev":
            continue
        if _is_successful_dev_run(run):
            latest_success_run = run
            break
        if str(run.get("status") or "").strip() in IN_PROGRESS_STATUSES:
            build_in_progress = True

    # If the newest 15 runs had no successful build, try one targeted fallback for success runs
    if latest_success_run is None and runs:
        fallback_headers = {k: v for k, v in headers.items() if k != "If-None-Match"}
        try:
            fb_res = requests.get(
                url,
                params={"branch": "dev", "status": "success", "per_page": 5},
                headers=fallback_headers,
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
            if fb_res.status_code == 200:
                fb_runs = (fb_res.json() or {}).get("workflow_runs") or []
                for run in fb_runs:
                    if _is_successful_dev_run(run):
                        latest_success_run = run
                        break
        except requests.RequestException:
            pass

    if latest_success_run is None:
        result = {
            "update_available": False,
            "status": "up_to_date",
            "channel_type": "dev_build",
            "branch": branch,
            "is_prerelease": False,
            "current_version": local_version,
            "current_tag": local_tag,
            "current_commit": local_short_commit,
            "current_run_number": local_run_number,
            "latest_version": local_version,
            "latest_tag": local_tag,
            "latest_commit": local_short_commit or None,
            "latest_run_number": local_run_number,
            "ahead_by": 0,
            "build_in_progress": build_in_progress,
            "release_name": "No dev builds found",
            "release_notes": (
                "No completed successful Docker image builds were found on the 'dev' branch yet."
                + ("\n\nNote: A dev build is currently running on GitHub Actions." if build_in_progress else "")
            ),
            "release_url": f"https://github.com/{repo}/actions/workflows/{DOCKER_WORKFLOW_FILE}",
            "published_at": None,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "cached": False,
            "cooldown": False,
            "cooldown_remaining": 0,
            "error": None,
        }
        with _cache_lock:
            _cache["key"] = cache_key
            _cache["data"] = result
            _cache["etag"] = etag
            _cache["last_check_time"] = now
        return result

    latest_sha = str(latest_success_run.get("head_sha") or "").strip()
    latest_short_sha = latest_sha[:7] if latest_sha else ""
    latest_run_number = _parse_run_number(latest_success_run.get("run_number"))
    head_commit = latest_success_run.get("head_commit") if isinstance(latest_success_run.get("head_commit"), dict) else {}
    head_commit_msg = str(head_commit.get("message") or "").strip() or "No commit message provided."
    published_at = latest_success_run.get("updated_at") or latest_success_run.get("created_at")
    run_url = latest_success_run.get("html_url")
    commit_url = f"https://github.com/{repo}/commit/{latest_sha}" if latest_sha else run_url

    latest_version = f"0.{latest_run_number}" if latest_run_number is not None else (latest_short_sha or "dev")

    update_available = False
    ahead_by: int | None = 0
    release_notes = head_commit_msg
    release_url = run_url or commit_url

    if _commits_match(local_commit, latest_sha):
        update_available = False
        ahead_by = 0
    elif local_version in PLACEHOLDER_VERSIONS or not local_commit:
        update_available = True
        ahead_by = None
        release_url = commit_url or run_url
    else:
        compare_data = _compare_commits(repo, headers, local_commit, latest_sha)
        if compare_data is not None:
            raw_ahead = compare_data.get("ahead_by")
            ahead_by = int(raw_ahead) if isinstance(raw_ahead, int) else 0
            if ahead_by > 0:
                update_available = True
                commits = compare_data.get("commits") if isinstance(compare_data.get("commits"), list) else []
                release_notes = _format_commit_notes(commits, head_commit_msg)
                release_url = compare_data.get("html_url") or commit_url or run_url
            else:
                update_available = False
        elif latest_run_number is not None and local_run_number is not None:
            update_available = latest_run_number > local_run_number
            ahead_by = None
            release_url = run_url or commit_url
        elif published_at and local_built_at:
            update_available = str(published_at) > str(local_built_at)
            ahead_by = None
            release_url = run_url or commit_url
        else:
            update_available = False
            ahead_by = None

    if update_available and ahead_by is not None and ahead_by > 0:
        commit_word = "commit" if ahead_by == 1 else "commits"
        if latest_run_number is not None:
            release_name = f"Dev Build #{latest_run_number} ({ahead_by} new {commit_word})"
        else:
            release_name = f"Dev Build {latest_short_sha} ({ahead_by} new {commit_word})"
    elif latest_run_number is not None:
        release_name = f"Dev Build #{latest_run_number}"
    else:
        release_name = f"Dev Build {latest_short_sha}".strip()

    if build_in_progress:
        release_notes = f"{release_notes}\n\nNote: A newer dev build is currently running on GitHub Actions."

    result = {
        "update_available": update_available,
        "status": "update_available" if update_available else "up_to_date",
        "channel_type": "dev_build",
        "branch": branch,
        "is_prerelease": False,
        "current_version": local_version,
        "current_tag": local_tag,
        "current_commit": local_short_commit,
        "current_run_number": local_run_number,
        "latest_version": latest_version,
        "latest_tag": "dev",
        "latest_commit": latest_short_sha or None,
        "latest_run_number": latest_run_number,
        "ahead_by": ahead_by,
        "build_in_progress": build_in_progress,
        "release_name": release_name,
        "release_notes": release_notes,
        "release_url": release_url,
        "published_at": published_at,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "cached": False,
        "cooldown": False,
        "cooldown_remaining": 0,
        "error": None,
    }

    with _cache_lock:
        _cache["key"] = cache_key
        _cache["data"] = result
        _cache["etag"] = etag
        _cache["last_check_time"] = now
    return result


def _check_release_updates(
    local_info: dict[str, Any],
    repo: str,
    headers: dict[str, str],
    cache_key: tuple[str, str, str],
    now: float,
) -> dict[str, Any]:
    branch = local_info.get("branch") or "main"
    local_version = local_info.get("version") or "0.01"
    local_tag = local_info.get("tag") or f"v{local_version}"
    local_commit = local_info.get("commit") or ""
    local_short_commit = local_info.get("short_commit") or ""
    local_run_number = local_info.get("run_number")

    url = f"https://api.github.com/repos/{repo}/releases"
    params = {"per_page": 20}

    res = requests.get(url, params=params, headers=headers, timeout=REQUEST_TIMEOUT_SECONDS)

    # 304 Not Modified: reuse cached successful result, 0 quota cost
    if res.status_code == 304:
        with _cache_lock:
            cached_data = _cache["data"]
            if _cache["key"] == cache_key and cached_data is not None and cached_data.get("status") != "error":
                _cache["last_check_time"] = now
                cached_result = dict(cached_data)
                cached_result["cached"] = True
                cached_result["cooldown"] = False
                cached_result["cooldown_remaining"] = 0
                cached_result["checked_at"] = datetime.now(timezone.utc).isoformat()
                return cached_result

    # Handle rate limits
    if res.status_code == 403:
        logger.warning("GitHub API rate limit exceeded when checking for releases.")
        err_res = _make_error_result(
            local_info,
            "GitHub API rate limit exceeded. Please try again later.",
            channel_type="release",
        )
        with _cache_lock:
            _cache["key"] = cache_key
            _cache["data"] = err_res
            _cache["etag"] = None
            _cache["last_check_time"] = now
        return err_res

    # Handle 404 (private repo or repo not found)
    if res.status_code == 404:
        err_msg = (
            f"Repository not found or access denied ({repo}). "
            "If private, ensure a valid GITHUB_TOKEN is configured in .env."
        )
        err_res = _make_error_result(local_info, err_msg, channel_type="release")
        with _cache_lock:
            _cache["key"] = cache_key
            _cache["data"] = err_res
            _cache["etag"] = None
            _cache["last_check_time"] = now
        return err_res

    res.raise_for_status()
    etag = res.headers.get("ETag")
    releases = res.json()

    if not isinstance(releases, list) or not releases:
        result = {
            "update_available": False,
            "status": "up_to_date",
            "channel_type": "release",
            "branch": branch,
            "is_prerelease": False,
            "current_version": local_version,
            "current_tag": local_tag,
            "current_commit": local_short_commit,
            "current_run_number": local_run_number,
            "latest_version": local_version,
            "latest_tag": local_tag,
            "latest_commit": None,
            "latest_run_number": None,
            "ahead_by": None,
            "build_in_progress": False,
            "release_name": "No Releases Published Yet",
            "release_notes": "No official releases have been published to GitHub yet.",
            "release_url": None,
            "published_at": None,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "cached": False,
            "cooldown": False,
            "cooldown_remaining": 0,
            "error": None,
        }
        with _cache_lock:
            _cache["key"] = cache_key
            _cache["data"] = result
            _cache["etag"] = etag
            _cache["last_check_time"] = now
        return result

    # Main track: only stable releases (prerelease == False, draft == False)
    target_release = None
    for r in releases:
        if not isinstance(r, dict) or r.get("draft"):
            continue
        if not r.get("prerelease"):
            target_release = r
            break

    if not target_release:
        result = {
            "update_available": False,
            "status": "up_to_date",
            "channel_type": "release",
            "branch": branch,
            "is_prerelease": False,
            "current_version": local_version,
            "current_tag": local_tag,
            "current_commit": local_short_commit,
            "current_run_number": local_run_number,
            "latest_version": local_version,
            "latest_tag": local_tag,
            "latest_commit": None,
            "latest_run_number": None,
            "ahead_by": None,
            "build_in_progress": False,
            "release_name": f"No {branch} releases found",
            "release_notes": f"No published releases found for the '{branch}' track.",
            "release_url": None,
            "published_at": None,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "cached": False,
            "cooldown": False,
            "cooldown_remaining": 0,
            "error": None,
        }
        with _cache_lock:
            _cache["key"] = cache_key
            _cache["data"] = result
            _cache["etag"] = etag
            _cache["last_check_time"] = now
        return result

    rel_tag = str(target_release.get("tag_name") or "").strip()
    rel_name = target_release.get("name") or rel_tag
    rel_body = target_release.get("body") or "No release notes provided."
    rel_url = target_release.get("html_url")
    rel_prerelease = bool(target_release.get("prerelease"))
    published_at = target_release.get("published_at") or target_release.get("created_at")

    update_available = False
    ahead_by: int | None = None
    is_untagged_branch_build = local_tag.lower() == branch.lower()

    if rel_tag and local_tag and rel_tag.lower() == local_tag.lower():
        update_available = False
    elif is_untagged_branch_build and local_commit and local_version not in PLACEHOLDER_VERSIONS:
        # Avoid comparing CI run-number versions (e.g. '0.128') as semver against release tags
        compare_data = _compare_commits(repo, headers, local_commit, rel_tag)
        if compare_data is not None:
            raw_ahead = compare_data.get("ahead_by")
            ahead_by = int(raw_ahead) if isinstance(raw_ahead, int) else 0
            update_available = ahead_by > 0
        else:
            update_available = False
    else:
        local_parsed = parse_semver(local_version)
        remote_parsed = parse_semver(rel_tag)

        if remote_parsed > local_parsed:
            update_available = True
        elif remote_parsed == local_parsed and remote_parsed != (0, 0, 0, 0, 0):
            # Same numbers, check tag string difference
            update_available = (rel_tag != local_tag)
        elif rel_tag and local_version in PLACEHOLDER_VERSIONS:
            # Initial placeholder version: any real release is an update
            update_available = True

    clean_remote_ver = rel_tag.lstrip("v") if rel_tag.startswith("v") else rel_tag

    result = {
        "update_available": update_available,
        "status": "update_available" if update_available else "up_to_date",
        "channel_type": "release",
        "branch": branch,
        "is_prerelease": rel_prerelease,
        "current_version": local_version,
        "current_tag": local_tag,
        "current_commit": local_short_commit,
        "current_run_number": local_run_number,
        "latest_version": clean_remote_ver,
        "latest_tag": rel_tag,
        "latest_commit": None,
        "latest_run_number": None,
        "ahead_by": ahead_by,
        "build_in_progress": False,
        "release_name": rel_name,
        "release_notes": rel_body,
        "release_url": rel_url,
        "published_at": published_at,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "cached": False,
        "cooldown": False,
        "cooldown_remaining": 0,
        "error": None,
    }

    with _cache_lock:
        _cache["key"] = cache_key
        _cache["data"] = result
        _cache["etag"] = etag
        _cache["last_check_time"] = now
    return result


def check_for_updates(force: bool = False) -> dict[str, Any]:
    """
    Checks GitHub for container updates on the active branch track:
    - 'dev' channel: tracks completed successful docker-publish.yaml Action runs on 'dev'.
    - 'main' channel: tracks latest stable published GitHub Release (prerelease == False).
    """
    now = time.time()
    local_info = get_local_version_metadata()
    branch = local_info.get("branch") or "dev"
    local_commit = local_info.get("commit") or ""
    repo = os.getenv("GITHUB_REPOSITORY", DEFAULT_REPO).strip()
    is_dev_track = branch.lower() == "dev"
    channel_type = "dev_build" if is_dev_track else "release"
    cache_key = (repo.lower(), branch.lower(), local_commit.lower())

    with _cache_lock:
        same_key = _cache["key"] == cache_key
        cached_data = _cache["data"]
        cached_etag = _cache["etag"] if same_key and cached_data and cached_data.get("status") != "error" else None
        time_since_last_check = now - _cache["last_check_time"]

        # Check force cooldown (60 seconds)
        if same_key and force and cached_data is not None and time_since_last_check < FORCE_COOLDOWN_SECONDS:
            cached_result = dict(cached_data)
            cached_result["cooldown"] = True
            cached_result["cooldown_remaining"] = int(FORCE_COOLDOWN_SECONDS - time_since_last_check)
            cached_result["cached"] = True
            return cached_result

        # Check regular cache TTL (30 minutes)
        if same_key and not force and cached_data is not None and time_since_last_check < CACHE_TTL_SECONDS:
            cached_result = dict(cached_data)
            cached_result["cached"] = True
            cached_result["cooldown"] = False
            cached_result["cooldown_remaining"] = 0
            return cached_result

    headers = _build_github_headers(etag=cached_etag)

    try:
        if is_dev_track:
            return _check_dev_workflow_updates(local_info, repo, headers, cache_key, now)
        return _check_release_updates(local_info, repo, headers, cache_key, now)
    except requests.RequestException as e:
        target = "GitHub Actions" if is_dev_track else "GitHub Releases"
        logger.warning(f"Network error querying {target}: {e}")
        err_res = _make_error_result(
            local_info,
            f"Could not reach {target}: {e}",
            channel_type=channel_type,
        )
        with _cache_lock:
            _cache["key"] = cache_key
            _cache["data"] = err_res
            _cache["etag"] = None
            _cache["last_check_time"] = now
        return err_res
    except Exception as e:
        logger.exception("Unexpected error during update check")
        return _make_error_result(
            local_info,
            f"Unexpected error during update check: {e}",
            channel_type=channel_type,
        )
