"""
Obtainium Non-Patched Sources Manager for AutoMorph Web Portal.

Manages tools/automorph-data/state/non_patched_sources.json (kept separate from
patched.json and config.yaml), queries GitHub releases for APK assets (with a
prerelease toggle and 1-release sanity check), generates Dart/ECMAScript-safe
case-sensitive apkFilterRegEx patterns, and reads Android package IDs from
remote GitHub APKs via HTTP Range requests + AXMLPrinter (zero disk writes).
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import re
import struct
import tempfile
import time
from typing import Any
import urllib.parse
import zlib

from pyaxmlparser.axmlprinter import AXMLPrinter
import requests

from . import config_manager, repo_version_checker

logger = logging.getLogger("automorph.obtainium_extras")

NON_PATCHED_SOURCES_PATH = config_manager.STATE_DIR / "non_patched_sources.json"

GITHUB_API_HEADERS = {
    "Accept": "application/vnd.github+json",
    "User-Agent": "AutoMorph-Web/1.0",
}
REQUEST_TIMEOUT_SECONDS = 10.0
APK_RANGE_TIMEOUT_SECONDS = 15.0
MAX_RANGE_CD_BYTES = 4 * 1024 * 1024                # 4 MB central directory cap
MAX_RANGE_MANIFEST_BYTES = 4 * 1024 * 1024          # 4 MB compressed manifest cap
MAX_DECOMPRESSED_MANIFEST_BYTES = 16 * 1024 * 1024  # 16 MB zip-bomb cap
MAX_REDIRECT_HOPS = 5
ALLOWED_APK_HOSTS = {
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
}

# Longer multi-part ABI names must match before shorter substrings.
_ARCH_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])("
    r"arm64[-_]v8a|armeabi[-_]v7a|arm[-_]v7a|x86[-_]64|"
    r"aarch64|armv8a|armv8|armv7a|armv7|armeabi|arm64|arm32|amd64|x64|x86|"
    r"universal|noarch"
    r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)

_ARCH_CANONICAL: dict[str, str] = {
    "arm64-v8a": "arm64-v8a", "arm64_v8a": "arm64-v8a", "arm64": "arm64-v8a",
    "armv8a": "arm64-v8a", "armv8": "arm64-v8a", "aarch64": "arm64-v8a",
    "armeabi-v7a": "armeabi-v7a", "armeabi_v7a": "armeabi-v7a", "arm-v7a": "armeabi-v7a",
    "armeabi": "armeabi-v7a", "armv7a": "armeabi-v7a", "armv7": "armeabi-v7a", "arm32": "armeabi-v7a",
    "x86_64": "x86_64", "x86-64": "x86_64", "amd64": "x86_64", "x64": "x86_64",
    "x86": "x86", "universal": "universal", "noarch": "universal", "all": "universal",
}

_INLINE_FLAG_RE = re.compile(r"\(\?[imsuxaL-]+(?:[:)])")
_PURE_NUMERIC_RE = re.compile(r"^\d+$")
_VERSION_TOKEN_RE = re.compile(r"^v?\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.]+)?$", re.IGNORECASE)
_SPLIT_DELIM_RE = re.compile(r"[-_.\s]+")


class ObtainiumExtrasError(ValueError):
    """Domain error carrying an HTTP status code for API responses."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _build_github_headers() -> dict[str, str]:
    headers = dict(GITHUB_API_HEADERS)
    token = os.getenv("GITHUB_TOKEN")
    if token and token.strip():
        headers["Authorization"] = f"Bearer {token.strip()}"
    return headers


# ---------------------------------------------------------------------------
# Regex Validation (strictly case-sensitive, Dart/ECMAScript compatible)
# ---------------------------------------------------------------------------

def validate_obtainium_regex(pattern: str) -> tuple[re.Pattern[str] | None, str | None]:
    if pattern == "":
        return None, None
    if _INLINE_FLAG_RE.search(pattern):
        return (
            None,
            "Inline regex flags like (?i) are not supported by Obtainium (Dart RegExp is strictly case-sensitive).",
        )
    try:
        return re.compile(pattern), None
    except re.error as exc:
        return None, f"Invalid regular expression: {exc}"


# ---------------------------------------------------------------------------
# Storage & CRUD
# ---------------------------------------------------------------------------

def _parse_json_string_field(value: Any, default_obj: Any, field_name: str) -> tuple[str, Any]:
    if value is None or value == "":
        return json.dumps(default_obj, separators=(",", ":")), default_obj
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ObtainiumExtrasError(f"Field '{field_name}' must be valid JSON: {exc}") from exc
        if type(parsed) is not type(default_obj):
            raise ObtainiumExtrasError(
                f"Field '{field_name}' must decode to a JSON {type(default_obj).__name__}."
            )
        return value, parsed
    if type(value) is type(default_obj):
        return json.dumps(value, separators=(",", ":")), value
    raise ObtainiumExtrasError(f"Field '{field_name}' must be a JSON {type(default_obj).__name__} or JSON string.")


def normalize_entry(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ObtainiumExtrasError("Each source entry must be a JSON object.")

    pkg_id = str(raw.get("id") or "").strip()
    if not pkg_id:
        raise ObtainiumExtrasError("Package ID ('id') is required.")
    if re.search(r"\s", pkg_id):
        raise ObtainiumExtrasError(f"Package ID '{pkg_id}' must not contain whitespace.")

    url = str(raw.get("url") or "").strip()
    parsed_url = urllib.parse.urlparse(url)
    if not url or parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
        raise ObtainiumExtrasError(f"Invalid URL '{url}'. Must start with http:// or https://.")

    override_source = raw.get("overrideSource")
    if override_source is not None:
        override_source = str(override_source).strip() or None

    gh_info = repo_version_checker.parse_repo_url(url)
    if gh_info and gh_info.get("host") == "github":
        url = gh_info["normalized_url"]
        if override_source is None:
            override_source = "GitHub"

    name = str(raw.get("name") or "").strip() or (
        gh_info["repo_name"] if gh_info and gh_info.get("repo_name") else pkg_id
    )
    author = str(raw.get("author") or "").strip() or (
        gh_info["owner"] if gh_info and gh_info.get("owner") else ""
    )

    try:
        preferred_apk_index = int(raw.get("preferredApkIndex", 0))
    except (TypeError, ValueError) as exc:
        raise ObtainiumExtrasError("preferredApkIndex must be an integer.") from exc

    _, settings_obj = _parse_json_string_field(raw.get("additionalSettings"), {}, "additionalSettings")
    apk_filter = str(settings_obj.get("apkFilterRegEx") or "")
    if apk_filter:
        _, regex_err = validate_obtainium_regex(apk_filter)
        if regex_err:
            raise ObtainiumExtrasError(regex_err)

    apk_urls_str, _ = _parse_json_string_field(raw.get("apkUrls"), [], "apkUrls")

    return {
        "id": pkg_id,
        "name": name,
        "author": author,
        "url": url,
        "latestVersion": str(raw.get("latestVersion") or "").strip(),
        "preferredApkIndex": preferred_apk_index,
        "overrideSource": override_source,
        "additionalSettings": json.dumps(settings_obj, separators=(",", ":")),
        "apkUrls": apk_urls_str,
    }


def load_sources(path: Path | None = None) -> list[dict[str, Any]]:
    target = path or NON_PATCHED_SOURCES_PATH
    if not target.is_file():
        return []
    try:
        with target.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as exc:
        logger.warning(f"Failed to read {target}: {exc}")
        return []

    if isinstance(data, list):
        items = data
    elif isinstance(data, dict) and isinstance(data.get("apps"), list):
        items = data["apps"]
    else:
        return []

    cleaned: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        copy = dict(item)
        for field in ("id", "name", "author", "url"):
            if isinstance(copy.get(field), str):
                copy[field] = copy[field].strip()
        cleaned.append(copy)
    return cleaned


def save_sources(sources: list[dict[str, Any]], path: Path | None = None) -> None:
    target = path or NON_PATCHED_SOURCES_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".non_patched_", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(sources, f, indent=2)
            f.write("\n")
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def add_source(raw: dict[str, Any], path: Path | None = None) -> dict[str, Any]:
    entry = normalize_entry(raw)
    sources = load_sources(path)
    if any(s.get("id") == entry["id"] for s in sources):
        raise ObtainiumExtrasError(
            f"A source with package ID '{entry['id']}' already exists.",
            status_code=409,
        )
    sources.append(entry)
    save_sources(sources, path)
    return entry


def update_source(original_id: str, raw: dict[str, Any], path: Path | None = None) -> dict[str, Any]:
    target_id = str(original_id or "").strip()
    if not target_id:
        raise ObtainiumExtrasError("Package ID is required.")

    entry = normalize_entry(raw)
    sources = load_sources(path)
    match_idx = next((i for i, s in enumerate(sources) if s.get("id") == target_id), None)
    if match_idx is None:
        raise ObtainiumExtrasError(f"Source '{target_id}' not found.", status_code=404)

    if entry["id"] != target_id and any(
        i != match_idx and s.get("id") == entry["id"] for i, s in enumerate(sources)
    ):
        raise ObtainiumExtrasError(
            f"Another source with package ID '{entry['id']}' already exists.",
            status_code=409,
        )

    sources[match_idx] = entry
    save_sources(sources, path)
    return entry


def delete_source(package_id: str, path: Path | None = None) -> dict[str, Any]:
    target_id = str(package_id or "").strip()
    sources = load_sources(path)
    remaining = [s for s in sources if s.get("id") != target_id]
    if len(remaining) == len(sources):
        raise ObtainiumExtrasError(f"Source '{target_id}' not found.", status_code=404)
    save_sources(remaining, path)
    return {"deleted": target_id, "count": len(remaining)}


# ---------------------------------------------------------------------------
# Architecture & Regex Generator
# ---------------------------------------------------------------------------

def normalize_arch(raw: str | None) -> str | None:
    return _ARCH_CANONICAL.get(raw.strip().lower()) if raw else None


def _extract_arch_from_filename(filename: str) -> str | None:
    stem = filename[:-4] if filename.lower().endswith(".apk") else filename
    for match in _ARCH_TOKEN_RE.finditer(stem):
        arch = normalize_arch(match.group(1))
        if arch:
            return arch
    return None


def _is_dynamic_token(token: str) -> bool:
    return bool(_PURE_NUMERIC_RE.match(token) or _VERSION_TOKEN_RE.match(token))


def _is_arch_token(token: str) -> bool:
    return normalize_arch(token) is not None


def tokenize_apk_filename(filename: str) -> list[str]:
    stem = filename[:-4] if filename.lower().endswith(".apk") else filename
    tokens: list[str] = []
    pos = 0
    for match in _ARCH_TOKEN_RE.finditer(stem):
        for part in _SPLIT_DELIM_RE.split(stem[pos:match.start()]):
            if part:
                tokens.append(part)
        tokens.append(match.group(1))
        pos = match.end()
    for part in _SPLIT_DELIM_RE.split(stem[pos:]):
        if part:
            tokens.append(part)
    return tokens


def _token_fragment(token: str, all_tokens: set[str]) -> str:
    escaped = re.escape(token).replace(r"\-", "-")
    if any(other != token and token in other for other in all_tokens):
        return rf"(?:^|[-_.\s]){escaped}(?:$|[-_.\s])"
    return escaped


def _matches_token(filename: str, token: str, all_tokens: set[str]) -> bool:
    return re.search(_token_fragment(token, all_tokens), filename) is not None


def generate_apk_filter_regex(
    selected_asset: str,
    latest_assets: list[str],
    auto_match_arch: bool = False,
) -> tuple[str, list[str]]:
    """
    Generates a version-independent, case-sensitive Dart/ECMAScript-compatible
    apkFilterRegEx for selected_asset relative to its sibling APK assets.
    """
    warnings: list[str] = []
    unique_assets = list(dict.fromkeys([a for a in latest_assets if a] + [selected_asset]))
    if len(unique_assets) <= 1:
        return "", warnings

    ext_match = re.search(r"(\.apk)$", selected_asset, re.IGNORECASE)
    ext_suffix = re.escape(ext_match.group(1)) if ext_match else r"\.apk"

    asset_tokens = {a: tokenize_apk_filename(a) for a in unique_assets}
    token_sets = {a: set(toks) for a, toks in asset_tokens.items()}
    all_tokens: set[str] = set().union(*token_sets.values())
    common_tokens: set[str] = set.intersection(*token_sets.values())
    selected_toks = [t for t in asset_tokens[selected_asset] if t not in common_tokens]

    def _variant_sig(toks: list[str]) -> tuple[str, ...]:
        return tuple(sorted(t for t in toks if not _is_arch_token(t) and not _is_dynamic_token(t)))

    if auto_match_arch:
        if _extract_arch_from_filename(selected_asset):
            sig = _variant_sig(selected_toks)
            target_assets = {
                a for a in unique_assets
                if _variant_sig([t for t in asset_tokens[a] if t not in common_tokens]) == sig
            }
        else:
            target_assets = {selected_asset}
            warnings.append(
                "Selected APK filename has no recognizable architecture label; auto-match arch may not separate variants."
            )
    else:
        target_assets = {selected_asset}

    unwanted_assets = {a for a in unique_assets if a not in target_assets}
    if not unwanted_assets:
        return "", warnings

    pos_candidates: list[str] = []
    for tok in selected_toks:
        if tok in pos_candidates or (auto_match_arch and _is_arch_token(tok)):
            continue
        if all(_matches_token(a, tok, all_tokens) for a in target_assets):
            pos_candidates.append(tok)

    stable_pos = sorted(
        (t for t in pos_candidates if not _is_dynamic_token(t)),
        key=lambda t: (0 if (not auto_match_arch and _is_arch_token(t)) else 1, selected_toks.index(t)),
    )
    dynamic_pos = [t for t in pos_candidates if _is_dynamic_token(t)]

    chosen_pos: list[str] = []
    remaining_unwanted = set(unwanted_assets)
    for pool, is_dynamic in ((stable_pos, False), (dynamic_pos, True)):
        while pool and remaining_unwanted:
            best_tok = max(
                pool,
                key=lambda t: (
                    sum(1 for a in remaining_unwanted if not _matches_token(a, t, all_tokens)),
                    -pool.index(t),
                ),
            )
            eliminated = {a for a in remaining_unwanted if not _matches_token(a, best_tok, all_tokens)}
            if not eliminated:
                break
            chosen_pos.append(best_tok)
            remaining_unwanted -= eliminated
            pool.remove(best_tok)
            if is_dynamic:
                warnings.append(f"Used numeric/version token '{best_tok}'; verify it survives future releases.")

    chosen_neg: list[str] = []
    if remaining_unwanted:
        neg_pool = {
            tok
            for a in remaining_unwanted
            for tok in asset_tokens[a]
            if tok not in common_tokens
            and not (auto_match_arch and _is_arch_token(tok))
            and not any(_matches_token(t_asset, tok, all_tokens) for t_asset in target_assets)
        }
        stable_neg = sorted(t for t in neg_pool if not _is_dynamic_token(t))
        dynamic_neg = sorted(t for t in neg_pool if _is_dynamic_token(t))
        for pool, is_dynamic in ((stable_neg, False), (dynamic_neg, True)):
            while pool and remaining_unwanted:
                best_tok = max(
                    pool,
                    key=lambda t: (
                        sum(1 for a in remaining_unwanted if _matches_token(a, t, all_tokens)),
                        -len(t),
                    ),
                )
                eliminated = {a for a in remaining_unwanted if _matches_token(a, best_tok, all_tokens)}
                if not eliminated:
                    break
                chosen_neg.append(best_tok)
                remaining_unwanted -= eliminated
                pool.remove(best_tok)
                if is_dynamic:
                    warnings.append(f"Used negative numeric/version token '{best_tok}'; verify on future releases.")

    if remaining_unwanted:
        warnings.append(
            "Could not uniquely separate the selected APK from: " + ", ".join(sorted(remaining_unwanted))
        )

    parts = [f"(?=.*{_token_fragment(t, all_tokens)})" for t in chosen_pos]
    parts += [f"(?!.*{_token_fragment(t, all_tokens)})" for t in chosen_neg]
    return f"^{''.join(parts)}.*{ext_suffix}$", warnings


# ---------------------------------------------------------------------------
# Release Sanity Check
# ---------------------------------------------------------------------------

def evaluate_regex_on_assets(
    pattern: str,
    assets: list[str],
    auto_match_arch: bool = False,
    compiled: re.Pattern[str] | None = None,
) -> dict[str, Any]:
    if pattern == "":
        matched = list(assets)
    else:
        if compiled is None:
            compiled, err = validate_obtainium_regex(pattern)
            if err or compiled is None:
                return {"status": "invalid", "error": err or "Invalid regex", "matched_assets": [], "total_assets": len(assets)}
        matched = [a for a in assets if compiled.search(a)]

    if len(matched) == 0:
        status = "broken"
    elif len(matched) == 1:
        status = "ok"
    elif auto_match_arch:
        arches = [_extract_arch_from_filename(a) for a in matched]
        status = "ok" if all(arches) and len(set(arches)) == len(arches) else "ambiguous"
    else:
        status = "ambiguous"

    return {"status": status, "matched_assets": matched, "total_assets": len(assets), "error": None}


def evaluate_regex_across_releases(
    pattern: str,
    latest_assets: list[str],
    previous_releases: list[dict[str, Any]],
    auto_match_arch: bool = False,
) -> dict[str, Any]:
    compiled, err = validate_obtainium_regex(pattern)
    if err:
        return {
            "regex": pattern,
            "regex_error": err,
            "latest_check": {"status": "invalid", "error": err, "matched_assets": [], "total_assets": len(latest_assets)},
            "previous_checks": [],
            "overall_status": "invalid",
        }

    latest_check = evaluate_regex_on_assets(pattern, latest_assets, auto_match_arch, compiled)
    previous_checks: list[dict[str, Any]] = []
    for rel in previous_releases:
        rel_assets = [a["name"] if isinstance(a, dict) else str(a) for a in (rel.get("assets") or [])]
        res = evaluate_regex_on_assets(pattern, rel_assets, auto_match_arch, compiled)
        res["tag_name"] = rel.get("tag_name") or ""
        res["published_at"] = rel.get("published_at") or ""
        res["prerelease"] = bool(rel.get("prerelease", False))
        previous_checks.append(res)

    statuses = [latest_check["status"]] + [c["status"] for c in previous_checks]
    if "invalid" in statuses or "broken" in statuses:
        overall = "failed" if latest_check["status"] in ("invalid", "broken") else "warning"
    elif "ambiguous" in statuses:
        overall = "warning"
    else:
        overall = "passed"

    return {
        "regex": pattern,
        "regex_error": None,
        "latest_check": latest_check,
        "previous_checks": previous_checks,
        "overall_status": overall,
    }


# ---------------------------------------------------------------------------
# GitHub Release Fetching
# ---------------------------------------------------------------------------

def _serialize_release(rel: dict[str, Any], target_arch: str | None) -> dict[str, Any]:
    apk_assets: list[dict[str, Any]] = []
    for asset in rel.get("assets") or []:
        name = str(asset.get("name") or "")
        if not name.lower().endswith(".apk"):
            continue
        arch = _extract_arch_from_filename(name)
        apk_assets.append({
            "name": name,
            "size": int(asset.get("size") or 0),
            "download_url": str(asset.get("browser_download_url") or ""),
            "arch": arch,
            "recommended": bool(target_arch and arch == target_arch),
        })

    if target_arch and not any(a["recommended"] for a in apk_assets):
        for a in apk_assets:
            if a["arch"] == "universal":
                a["recommended"] = True

    return {
        "tag_name": str(rel.get("tag_name") or ""),
        "name": str(rel.get("name") or rel.get("tag_name") or ""),
        "published_at": str(rel.get("published_at") or ""),
        "prerelease": bool(rel.get("prerelease", False)),
        "assets": apk_assets,
    }


def _github_rate_limit_message(resp: requests.Response) -> str:
    reset_ts = resp.headers.get("X-RateLimit-Reset")
    hint = ""
    if reset_ts and reset_ts.isdigit():
        mins = max(1, int((int(reset_ts) - time.time()) / 60))
        hint = f" Try again in ~{mins} min."
    if os.getenv("GITHUB_TOKEN", "").strip():
        return f"GitHub API rate limit exceeded for configured GITHUB_TOKEN.{hint}"
    return f"GitHub API rate limit exceeded. Configure GITHUB_TOKEN in .env or try again later.{hint}"


def inspect_github_releases(
    url: str,
    include_prereleases: bool = False,
    previous_limit: int = 1,
) -> dict[str, Any]:
    parsed = repo_version_checker.parse_repo_url(url)
    if not parsed or parsed.get("host") != "github":
        raise ObtainiumExtrasError(
            "Please enter a valid GitHub repository URL (e.g., https://github.com/owner/repo)."
        )

    slug, owner, repo_name = parsed["slug"], parsed["owner"], parsed["repo_name"]
    target_arch = normalize_arch(
        config_manager.get_all_settings().get("system", {}).get("architecture") or "arm64-v8a"
    )

    api_url = f"https://api.github.com/repos/{owner}/{repo_name}/releases?per_page=15"
    try:
        resp = requests.get(api_url, headers=_build_github_headers(), timeout=REQUEST_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise ObtainiumExtrasError(f"Failed to reach GitHub API: {exc}", status_code=502) from exc

    if resp.status_code == 404:
        raise ObtainiumExtrasError(f"GitHub repository '{slug}' not found (or private).", status_code=404)
    if resp.status_code in (403, 429) and resp.headers.get("X-RateLimit-Remaining") == "0":
        raise ObtainiumExtrasError(_github_rate_limit_message(resp), status_code=429)
    if resp.status_code != 200:
        raise ObtainiumExtrasError(f"GitHub API returned HTTP {resp.status_code} for '{slug}'.", status_code=502)

    try:
        raw_releases = resp.json()
    except ValueError as exc:
        raise ObtainiumExtrasError("Invalid JSON response from GitHub API.", status_code=502) from exc

    if not isinstance(raw_releases, list):
        raise ObtainiumExtrasError("Unexpected GitHub API response format.", status_code=502)

    matching = [
        r for r in raw_releases
        if isinstance(r, dict)
        and not r.get("draft", False)
        and (include_prereleases or not r.get("prerelease", False))
    ]
    if not matching:
        kind = "releases" if include_prereleases else "stable releases (try enabling 'Include prereleases')"
        raise ObtainiumExtrasError(f"No {kind} found for '{slug}'.", status_code=404)

    serialized = [_serialize_release(r, target_arch) for r in matching[: 1 + max(0, previous_limit)]]
    latest = serialized[0]
    if not latest["assets"]:
        raise ObtainiumExtrasError(
            f"Latest release '{latest['tag_name']}' of '{slug}' does not contain any .apk assets.",
            status_code=404,
        )

    return {
        "repo": {"owner": owner, "name": repo_name, "slug": slug, "url": parsed["normalized_url"]},
        "include_prereleases": bool(include_prereleases),
        "default_arch": target_arch or "arm64-v8a",
        "latest_release": latest,
        "previous_releases": serialized[1:],
    }


# ---------------------------------------------------------------------------
# Remote Package ID Lookup (HTTP Range requests + AXMLPrinter, zero disk writes)
# ---------------------------------------------------------------------------

def _validate_apk_download_url(url: str) -> str:
    cleaned = str(url or "").strip()
    parsed = urllib.parse.urlparse(cleaned)
    host = parsed.netloc.lower().split(":", 1)[0]
    if parsed.scheme != "https" or host not in ALLOWED_APK_HOSTS:
        raise ObtainiumExtrasError(f"Refusing to read APK from untrusted host '{host or cleaned}'.", status_code=400)
    return cleaned


def _fetch_byte_range(url: str, start: int, end: int, session: requests.Session, max_bytes: int) -> bytes:
    expected = end - start + 1
    if expected <= 0 or expected > max_bytes:
        raise ObtainiumExtrasError("Requested APK range exceeds safety limit.", status_code=413)
    resp = session.get(
        url,
        headers={"Range": f"bytes={start}-{end}"},
        stream=True,
        allow_redirects=False,
        timeout=APK_RANGE_TIMEOUT_SECONDS,
    )
    try:
        if resp.status_code != 206:
            raise ObtainiumExtrasError(
                f"Expected HTTP 206 Partial Content for APK range request, got HTTP {resp.status_code}.",
                status_code=502,
            )
        chunks: list[bytes] = []
        total = 0
        for chunk in resp.iter_content(chunk_size=65536):
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                raise ObtainiumExtrasError("APK range response exceeded safety limit.", status_code=413)
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        resp.close()


def _resolve_range_url_and_size(download_url: str, session: requests.Session) -> tuple[str, int]:
    current_url = _validate_apk_download_url(download_url)
    for _ in range(MAX_REDIRECT_HOPS + 1):
        resp = session.get(
            current_url,
            headers={"Range": "bytes=0-0"},
            stream=True,
            allow_redirects=False,
            timeout=APK_RANGE_TIMEOUT_SECONDS,
        )
        try:
            if resp.status_code in (301, 302, 303, 307, 308):
                location = resp.headers.get("Location")
                if not location:
                    raise ObtainiumExtrasError("APK redirect missing Location header.", status_code=502)
                current_url = _validate_apk_download_url(urllib.parse.urljoin(current_url, location))
                continue
            if resp.status_code == 206:
                m = re.match(r"bytes\s+\d+-\d+/(\d+)$", (resp.headers.get("Content-Range") or "").strip(), re.IGNORECASE)
                total = int(m.group(1)) if m else 0
                if total < 22:
                    raise ObtainiumExtrasError("Invalid Content-Range header from APK server.", status_code=502)
                return current_url, total
            if resp.status_code == 200:
                raise ObtainiumExtrasError(
                    "Remote host does not support HTTP range requests; enter Package ID manually.",
                    status_code=502,
                )
            raise ObtainiumExtrasError(f"Failed to probe APK on GitHub (HTTP {resp.status_code}).", status_code=502)
        finally:
            resp.close()
    raise ObtainiumExtrasError("Too many redirects while probing APK.", status_code=502)


def inspect_apk_from_url(download_url: str) -> dict[str, str]:
    """Reads only AndroidManifest.xml over HTTP Range requests and returns {'package_id': ...}."""
    session = requests.Session()
    session.headers["User-Agent"] = GITHUB_API_HEADERS["User-Agent"]
    try:
        final_url, total_size = _resolve_range_url_and_size(download_url, session)

        # 1. Fetch tail containing End of Central Directory (<= 65,557 bytes)
        tail_size = min(total_size, 65557)
        tail_start = total_size - tail_size
        tail = _fetch_byte_range(final_url, tail_start, total_size - 1, session, 65557 + 1024)

        eocd_pos = -1
        search_from = len(tail)
        while (idx := tail.rfind(b"PK\x05\x06", 0, search_from)) >= 0:
            if idx + 22 <= len(tail) and idx + 22 + struct.unpack_from("<H", tail, idx + 20)[0] == len(tail):
                eocd_pos = idx
                break
            search_from = idx
        if eocd_pos < 0:
            raise ObtainiumExtrasError("APK does not contain a valid ZIP End of Central Directory.", status_code=422)

        _, _, _, _, _, cd_size, cd_offset, _ = struct.unpack_from("<4sHHHHIIH", tail, eocd_pos)
        if cd_size <= 0 or cd_size > MAX_RANGE_CD_BYTES or cd_offset + cd_size > total_size:
            raise ObtainiumExtrasError("APK central directory is missing or too large to inspect remotely.", status_code=422)

        # 2. Fetch Central Directory (reuse tail bytes if overlapping)
        if cd_offset >= tail_start:
            cd_data = tail[cd_offset - tail_start : cd_offset - tail_start + cd_size]
        else:
            cd_data = _fetch_byte_range(final_url, cd_offset, cd_offset + cd_size - 1, session, MAX_RANGE_CD_BYTES)

        # 3. Locate AndroidManifest.xml in Central Directory
        manifest_entry: tuple[int, int, int, int] | None = None
        pos = 0
        while pos + 46 <= len(cd_data) and cd_data[pos : pos + 4] == b"PK\x01\x02":
            method = struct.unpack_from("<H", cd_data, pos + 10)[0]
            comp_size, uncomp_size = struct.unpack_from("<II", cd_data, pos + 20)
            fname_len, extra_len, comment_len = struct.unpack_from("<HHH", cd_data, pos + 28)
            local_offset = struct.unpack_from("<I", cd_data, pos + 42)[0]
            name_end = pos + 46 + fname_len
            if name_end > len(cd_data):
                break
            if cd_data[pos + 46 : name_end].decode("utf-8", errors="replace") == "AndroidManifest.xml":
                manifest_entry = (method, comp_size, uncomp_size, local_offset)
                break
            pos = name_end + extra_len + comment_len

        if manifest_entry is None:
            raise ObtainiumExtrasError("AndroidManifest.xml not found in APK.", status_code=422)

        method, comp_size, uncomp_size, local_offset = manifest_entry
        if comp_size <= 0 or comp_size > MAX_RANGE_MANIFEST_BYTES or uncomp_size > MAX_DECOMPRESSED_MANIFEST_BYTES:
            raise ObtainiumExtrasError("AndroidManifest.xml exceeds remote inspection size limit.", status_code=422)

        # 4. Fetch Local File Header + compressed AndroidManifest.xml
        fetch_end = min(total_size - 1, local_offset + 30 + 512 + comp_size - 1)
        local_buf = _fetch_byte_range(final_url, local_offset, fetch_end, session, MAX_RANGE_MANIFEST_BYTES + 65536)
        if len(local_buf) < 30 or local_buf[:4] != b"PK\x03\x04":
            raise ObtainiumExtrasError("Invalid ZIP local file header for AndroidManifest.xml.", status_code=422)

        local_fname_len, local_extra_len = struct.unpack_from("<HH", local_buf, 26)
        data_start = 30 + local_fname_len + local_extra_len
        data_end = data_start + comp_size
        if data_end > len(local_buf):
            missing_end = local_offset + data_end - 1
            if missing_end >= total_size:
                raise ObtainiumExtrasError("Truncated AndroidManifest.xml entry in remote APK.", status_code=422)
            local_buf += _fetch_byte_range(
                final_url, local_offset + len(local_buf), missing_end, session, MAX_RANGE_MANIFEST_BYTES + 65536
            )

        comp_bytes = local_buf[data_start:data_end]
        if method == 0:
            manifest_bytes = comp_bytes
        elif method == 8:
            decomp = zlib.decompressobj(-zlib.MAX_WBITS)
            manifest_bytes = decomp.decompress(comp_bytes, MAX_DECOMPRESSED_MANIFEST_BYTES + 1)
            if len(manifest_bytes) > MAX_DECOMPRESSED_MANIFEST_BYTES:
                raise ObtainiumExtrasError("Decompressed AndroidManifest.xml exceeds safety limit.", status_code=422)
            manifest_bytes += decomp.flush()
        else:
            raise ObtainiumExtrasError(f"Unsupported ZIP compression method ({method}).", status_code=422)
    except ObtainiumExtrasError:
        raise
    except requests.RequestException as exc:
        raise ObtainiumExtrasError(f"Failed to read remote APK metadata: {exc}", status_code=502) from exc
    finally:
        session.close()

    try:
        root = AXMLPrinter(manifest_bytes).get_xml_obj()
        package_id = (root.attrib.get("package") or "").strip() if root is not None else ""
    except Exception as exc:
        raise ObtainiumExtrasError(f"Could not parse AndroidManifest.xml from APK: {exc}", status_code=422) from exc

    if not package_id:
        raise ObtainiumExtrasError("Could not detect package ID from APK manifest.", status_code=422)

    return {"package_id": package_id}
