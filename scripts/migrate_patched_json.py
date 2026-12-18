#!/usr/bin/env python3
"""
Migration script for AutoMorph patched.json schema.

Migrates pre-restructure (pre-v0.44) flat patched.json entries and legacy
patch-domain formats (e.g. list-typed patch.repos / applied_patches, missing
repo owner metadata) into the modern nested four-domain schema:
  - metadata: {"time": str, "time_ms": int, ...}
  - package:  {"clean_name": str, "source_package_name": str, "patched_package_name": str, ...}
  - file:     {"file_name": str, "location": str, "url": str, "size_bytes": int, ...}
  - patch:    {"applied_patches": dict, "patch_aliases": dict, "repos": dict, ...}

This script is temporary prior to AutoMorph v1.0 and can be safely deleted once
all existing instances have upgraded past v1.0.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


def _parse_repo_url(repo_url: str | None) -> tuple[str, str, str]:
    """Extracts (owner, repo_name, repo_type) from a GitHub/GitLab repo URL."""
    if not repo_url or not isinstance(repo_url, str) or not repo_url.startswith(("http://", "https://")):
        return ("Unknown Owner", "Unknown Repo Name", "Unknown Repo Type")

    parsed = urlparse(repo_url.rstrip("/"))
    host = (parsed.hostname or "").lower()
    repo_type = host.split(".")[0] if host else "Unknown Repo Type"
    parts = [p for p in parsed.path.strip("/").split("/") if p]
    owner = parts[0] if len(parts) >= 1 else "Unknown Owner"
    repo_name = parts[1].removesuffix(".git") if len(parts) >= 2 else "Unknown Repo Name"
    return (owner, repo_name, repo_type)


def _normalize_repos(raw_repos: Any) -> dict[str, dict[str, Any]]:
    """Normalizes legacy list or malformed patch.repos values into a nested dict."""
    if isinstance(raw_repos, dict):
        normalized: dict[str, dict[str, Any]] = {}
        for repo, details in raw_repos.items():
            if isinstance(details, dict):
                normalized[repo] = details
            elif isinstance(details, str):
                normalized[repo] = {
                    details: {"path": None, "version": None, "sha": None, "applied": True}
                }
        return normalized

    if isinstance(raw_repos, list):
        normalized = {}
        for item in raw_repos:
            if isinstance(item, str) and item:
                normalized.setdefault(item, {})["latest"] = {
                    "path": None,
                    "version": None,
                    "sha": None,
                    "applied": True,
                }
            elif isinstance(item, dict):
                repo_url = item.get("url") or item.get("repo")
                if repo_url:
                    channel = item.get("channel") or "latest"
                    normalized.setdefault(repo_url, {})[channel] = {
                        "path": item.get("path"),
                        "version": item.get("version"),
                        "sha": item.get("sha"),
                        "applied": item.get("applied", True),
                    }
        return normalized

    return {}


def _normalize_applied_patches(raw_applied: Any) -> dict[str, dict[str, Any]]:
    """Normalizes legacy applied_patches entries and backfills owner/repo metadata."""
    normalized: dict[str, dict[str, Any]] = {}

    if isinstance(raw_applied, dict):
        for patch_name, val in raw_applied.items():
            if isinstance(val, dict):
                repo = val.get("repo")
                parsed_owner, parsed_repo_name, parsed_repo_type = _parse_repo_url(repo)
                entry = dict(val)
                entry["repo"] = repo
                entry["owner"] = val.get("owner") or parsed_owner
                entry["repo_name"] = val.get("repo_name") or parsed_repo_name
                entry["repo_type"] = val.get("repo_type") or parsed_repo_type
                entry.setdefault("options", "Unable to determine patch options")
                entry.setdefault("alias", "Unable to detemine alias")
                normalized[patch_name] = entry
            elif isinstance(val, str):
                repo = val if val.startswith(("http://", "https://")) else None
                owner, repo_name, repo_type = _parse_repo_url(repo)
                normalized[patch_name] = {
                    "repo": repo,
                    "owner": owner,
                    "repo_name": repo_name,
                    "repo_type": repo_type,
                    "options": "Unable to determine patch options",
                    "alias": "Unable to detemine alias",
                }
        return normalized

    if isinstance(raw_applied, list):
        for item in raw_applied:
            if isinstance(item, str) and item:
                normalized[item] = {
                    "repo": None,
                    "owner": "Unknown Owner",
                    "repo_name": "Unknown Repo Name",
                    "repo_type": "Unknown Repo Type",
                    "options": "Unable to determine patch options",
                    "alias": "Unable to detemine alias",
                }
            elif isinstance(item, dict):
                patch_name = item.get("name") or item.get("patch")
                if not patch_name:
                    continue
                repo = item.get("repo")
                parsed_owner, parsed_repo_name, parsed_repo_type = _parse_repo_url(repo)
                normalized[patch_name] = {
                    "repo": repo,
                    "owner": item.get("owner") or parsed_owner,
                    "repo_name": item.get("repo_name") or parsed_repo_name,
                    "repo_type": item.get("repo_type") or parsed_repo_type,
                    "options": item.get("options", "Unable to determine patch options"),
                    "alias": item.get("alias", "Unable to detemine alias"),
                }
        return normalized

    return {}


def is_legacy_entry(entry: Any) -> bool:
    """Checks whether a version entry in patched.json requires schema migration."""
    if not isinstance(entry, dict):
        return False
    # A modern entry must have dictionary blocks for metadata, package, file, and patch
    if not isinstance(entry.get("metadata"), dict):
        return True
    if not isinstance(entry.get("package"), dict):
        return True
    if not isinstance(entry.get("file"), dict):
        return True
    patch = entry.get("patch")
    if not isinstance(patch, dict):
        return True
    repos = patch.get("repos")
    if not isinstance(repos, dict) or any(not isinstance(v, dict) for v in repos.values()):
        return True
    applied_patches = patch.get("applied_patches")
    if not isinstance(applied_patches, dict):
        return True
    for val in applied_patches.values():
        if not isinstance(val, dict):
            return True
        if any(k not in val for k in ("owner", "repo_name", "repo_type")):
            return True
    return False


def migrate_version_entry(pkg_name: str, ver_name: str, old: dict[str, Any]) -> dict[str, Any]:
    """
    Normalizes a single version record into the restructured four-domain schema.
    Accommodates both completely flat legacy records and partially restructured records.
    """
    old_meta = old.get("metadata") if isinstance(old.get("metadata"), dict) else {}
    old_pkg = old.get("package") if isinstance(old.get("package"), dict) else {}
    old_file = old.get("file") if isinstance(old.get("file"), dict) else {}
    old_patch = old.get("patch") if isinstance(old.get("patch"), dict) else {}

    # 1. Metadata domain (preserve existing keys such as icon_url and summary)
    time_str = old_meta.get("time") or old.get("time") or ""
    time_ms = old_meta.get("time_ms") if old_meta.get("time_ms") is not None else old.get("time_ms")
    if time_ms is None and time_str:
        try:
            time_ms = int(datetime.strptime(time_str, "%Y-%m-%d %H:%M:%S").timestamp() * 1000)
        except Exception:
            time_ms = 0
    elif time_ms is None:
        time_ms = 0

    metadata_block = dict(old_meta)
    metadata_block["time"] = time_str
    metadata_block["time_ms"] = time_ms

    # 2. Package domain
    p_code = old_pkg.get("patched_version_code") if old_pkg.get("patched_version_code") is not None else (
        old.get("patched_version_code") if old.get("patched_version_code") is not None else old.get("version_code", 0)
    )
    s_code = old_pkg.get("source_version_code") if old_pkg.get("source_version_code") is not None else (
        old.get("source_version_code") if old.get("source_version_code") is not None else old.get("version_code", 0)
    )

    # 3. File domain
    location = old_file.get("location") or old.get("location") or ""
    file_name = old_file.get("file_name") or old.get("file_name")
    if not file_name:
        file_name = Path(location).name if location else f"{pkg_name}_{ver_name}_patched.apk"

    size_bytes = old_file.get("size_bytes") if old_file.get("size_bytes") is not None else old.get("size_bytes", 0)
    try:
        size_bytes_int = int(size_bytes)
    except (ValueError, TypeError):
        size_bytes_int = 0

    file_size_str = old_file.get("file_size") or old.get("file_size") or "0 B"

    # 4. Patch domain
    raw_repos = old_patch.get("repos") if "repos" in old_patch else old.get("repos")
    repos = _normalize_repos(raw_repos)

    raw_applied = old_patch.get("applied_patches") if "applied_patches" in old_patch else old.get("applied_patches")
    applied_patches = _normalize_applied_patches(raw_applied)

    strat = old_patch.get("strat") or old.get("strat") or 1
    attempt = old_patch.get("attempt") or old.get("attempt") or 1

    return {
        "metadata": metadata_block,
        "package": {
            "clean_name": old_pkg.get("clean_name") or old.get("clean_name") or pkg_name,
            "source_package_name": old_pkg.get("source_package_name") or old.get("source_package_name") or pkg_name,
            "patched_package_name": old_pkg.get("patched_package_name") or old.get("patched_package_name") or pkg_name,
            "patched_version_name": str(old_pkg.get("patched_version_name") or old.get("patched_version_name") or ver_name),
            "source_version_name": str(old_pkg.get("source_version_name") or old.get("source_version_name") or ver_name),
            "patched_version_code": int(p_code) if p_code is not None else 0,
            "source_version_code": int(s_code) if s_code is not None else 0,
            "arch": old_pkg.get("arch") or old.get("arch") or "arm64-v8a",
            "min_sdk": old_pkg.get("min_sdk") if "min_sdk" in old_pkg else old.get("min_sdk"),
            "target_sdk": old_pkg.get("target_sdk") if "target_sdk" in old_pkg else old.get("target_sdk")
        },
        "file": {
            "file_name": file_name,
            "location": location,
            "url": old_file.get("url") or old.get("url") or "",
            "size_bytes": size_bytes_int,
            "file_size": file_size_str,
            "sha256": old_file.get("sha256") or old.get("sha256") or ""
        },
        "patch": {
            "applied_patches": applied_patches,
            "patch_aliases": old_patch.get("patch_aliases") or old.get("patch_aliases") or {},
            "repos": repos,
            "strat": strat,
            "attempt": attempt,
            "morphe_desktop_version": old_patch.get("morphe_desktop_version") or old.get("morphe_desktop_version") or "Unknown"
        }
    }


def migrate_patched_json(patched_json_path: Path | str, backup: bool = True) -> bool:
    """
    Checks if patched.json contains any legacy entries and migrates them in-place.
    Returns True if migrations were applied, False otherwise.
    """
    target = Path(patched_json_path)
    if not target.is_file():
        return False

    try:
        with open(target, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        logger.warning(f"Failed to read {target} for migration check: {e}")
        return False

    if not isinstance(data, dict):
        return False

    migrated_count = 0
    migrated_data: dict[str, dict[str, Any]] = {}

    for pkg_name, versions in data.items():
        if not isinstance(versions, dict):
            migrated_data[pkg_name] = versions
            continue

        migrated_data[pkg_name] = {}
        for ver_name, ver_entry in versions.items():
            if is_legacy_entry(ver_entry):
                migrated_data[pkg_name][ver_name] = migrate_version_entry(pkg_name, ver_name, ver_entry)
                migrated_count += 1
            else:
                migrated_data[pkg_name][ver_name] = ver_entry

    if migrated_count == 0:
        logger.debug(f"No legacy entries found in {target}; migration skipped.")
        return False

    logger.info(f"[*] Found {migrated_count} legacy version record(s) in {target}. Migrating schema...")

    # Optional backup
    if backup:
        bak_file = target.with_suffix(".json.bak")
        try:
            shutil.copy2(target, bak_file)
            logger.info(f" ├── Created backup of pre-migration patched.json at: {bak_file}")
        except Exception as e:
            logger.warning(f" ├── Could not create backup at {bak_file}: {e}")

    # Atomic write
    tmp_file = target.with_suffix(".tmp")
    try:
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(migrated_data, f, indent=2)
        tmp_file.replace(target)
        logger.info(f" └── [✓] Successfully migrated {migrated_count} record(s) in {target}.")
        return True
    except Exception as e:
        logger.error(f" └── [!] Failed to write migrated data to {target}: {e}")
        if tmp_file.is_file():
            tmp_file.unlink(missing_ok=True)
        return False


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    parser = argparse.ArgumentParser(description="Migrate AutoMorph patched.json to the restructured v0.44+ schema.")
    parser.add_argument("--patched-json", "-f", type=Path, help="Path to patched.json file")
    parser.add_argument("--state-dir", "-s", type=Path, help="Path to tools/automorph-data/state directory")
    parser.add_argument("--no-backup", action="store_true", help="Do not create a .bak copy before migrating")
    args = parser.parse_args()

    project_root = Path(os.getenv("AUTOMORPH_ROOT", Path(__file__).resolve().parent.parent))
    target_file = args.patched_json

    if not target_file:
        state_dir = args.state_dir or (project_root / "tools" / "automorph-data" / "state")
        target_file = state_dir / "patched.json"

    if not target_file.is_file():
        logger.error(f"[!] Error: Target patched.json not found at: {target_file}")
        sys.exit(1)

    migrated = migrate_patched_json(target_file, backup=not args.no_backup)
    if migrated:
        logger.info("[✓] Migration completed successfully.")
    else:
        logger.info("[✓] No migration needed. All entries are up to date.")


if __name__ == "__main__":
    main()
