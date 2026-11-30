#!/usr/bin/env python3
"""
Migration script for AutoMorph config.yaml and legacy options filenames.

Converts pre-channel-support config.yaml package entries:
  - Plain string repo URLs (`- https://...`) -> `{"url": ..., "pre-release": False}`
  - Package-level `pre-release: True/False` -> hoisted onto each repo in that package
  - Preserves all comments, section headers, and commented-out package blocks

Also migrates legacy `<owner>_options.json` files to `<owner>_options_<channel>.json`
when the channel-suffixed file does not already exist.

This script is temporary prior to AutoMorph v1.0 and can be removed per MIGRATION_WEB_V1.md.
"""

from __future__ import annotations

import argparse
import logging
import re
import shutil
import sys
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

_PACKAGES_HEADER_RE = re.compile(r"^\s*(packages|apps)\s*:\s*(?:#.*)?$")
_TOP_LEVEL_KEY_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*\s*:")
_PKG_START_RE = re.compile(r"^\s*(?:#\s*)?-\s+(?:package_name|package)\s*:\s*(\S+)")
_REPOS_HEADER_RE = re.compile(r"^(\s*)(?:#\s*)?repos\s*:\s*(?:#.*)?$")
_PLAIN_REPO_RE = re.compile(r"^(\s*(?:#\s*)?)-\s+(https?://\S+)(\s+#.*)?\s*$")
_URL_REPO_RE = re.compile(r"^(\s*(?:#\s*)?)-\s+url\s*:\s*(\S+)")
_PRE_RELEASE_LINE_RE = re.compile(r"^(\s*)(?:#\s*)?pre-release\s*:\s*(true|false)\s*(?:#.*)?$", re.IGNORECASE)


def _uncommented_indent(line: str) -> int:
    stripped = re.sub(r"^(\s*)#\s?", r"\1", line)
    return len(stripped) - len(stripped.lstrip(" "))


def _extract_repo_owner(repo_url: str) -> str | None:
    match = re.search(r"https?://[^/]+/([^/\s]+)/([^/\s#]+)", repo_url.strip())
    return match.group(1) if match else None


def _migrate_package_block(block_lines: list[str]) -> tuple[list[str], bool]:
    """Converts a single package YAML block (active or commented) to per-repo dict format."""
    repos_indent: int | None = None
    pkg_pre_release: bool | None = None
    pkg_pre_release_idx: int | None = None

    in_url_item = False
    url_item_indent: int | None = None

    for idx, line in enumerate(block_lines):
        if not line.strip():
            continue

        indent = _uncommented_indent(line)
        repos_match = _REPOS_HEADER_RE.match(line)
        if repos_match:
            repos_indent = indent
            in_url_item = False
            continue

        if _URL_REPO_RE.match(line):
            in_url_item = True
            url_item_indent = indent
            continue

        if _PLAIN_REPO_RE.match(line):
            in_url_item = False
            continue

        pre_match = _PRE_RELEASE_LINE_RE.match(line)
        if pre_match:
            is_repo_child = in_url_item and url_item_indent is not None and indent > url_item_indent
            if not is_repo_child and (repos_indent is None or indent <= repos_indent):
                pkg_pre_release = pre_match.group(2).lower() == "true"
                pkg_pre_release_idx = idx
            continue

        if repos_indent is not None and indent <= repos_indent:
            in_url_item = False

    changed = False
    new_lines: list[str] = []
    default_pre_str = "True" if pkg_pre_release else "False"

    for idx, line in enumerate(block_lines):
        if idx == pkg_pre_release_idx:
            changed = True
            continue

        plain_match = _PLAIN_REPO_RE.match(line)
        if plain_match:
            prefix, url, trailing_comment = plain_match.groups()
            trailing = trailing_comment or ""
            new_lines.append(f"{prefix}- url: {url}{trailing}\n")
            new_lines.append(f"{prefix}  pre-release: {default_pre_str}\n")
            changed = True
            continue

        new_lines.append(line)

    return new_lines, changed


def migrate_config_yaml(config_path: Path | str, backup: bool = True) -> bool:
    """
    Migrates legacy config.yaml entries in-place while preserving comments and layout.
    Returns True if any changes were written, False otherwise.
    """
    target = Path(config_path)
    if not target.is_file():
        return False

    try:
        with target.open("r", encoding="utf-8") as f:
            lines = f.readlines()
    except Exception as e:
        logger.warning(f"Failed to read {target} for config migration check: {e}")
        return False

    apps_start = -1
    apps_end = len(lines)
    blocks: list[tuple[int, int]] = []
    current_start: int | None = None

    for idx, line in enumerate(lines):
        if apps_start == -1:
            if _PACKAGES_HEADER_RE.match(line):
                apps_start = idx
            continue

        if line.strip() and not line.startswith((" ", "\t")) and not line.lstrip().startswith("#"):
            if _TOP_LEVEL_KEY_RE.match(line):
                apps_end = idx
                if current_start is not None:
                    blocks.append((current_start, idx))
                    current_start = None
                break

        if _PKG_START_RE.match(line):
            if current_start is not None:
                blocks.append((current_start, idx))
            current_start = idx

    if current_start is not None:
        blocks.append((current_start, apps_end))

    if apps_start == -1 or not blocks:
        return False

    any_changed = False
    updated_lines: list[str] = lines[: blocks[0][0]]

    for i, (start, end) in enumerate(blocks):
        migrated_block, block_changed = _migrate_package_block(lines[start:end])
        if block_changed:
            any_changed = True
        updated_lines.extend(migrated_block)
        next_start = blocks[i + 1][0] if i + 1 < len(blocks) else len(lines)
        if end < next_start:
            updated_lines.extend(lines[end:next_start])

    if not any_changed:
        return False

    logger.info(f"[*] Migrating legacy repo format in {target}...")

    if backup:
        bak_file = target.with_suffix(".yaml.bak")
        try:
            shutil.copy2(target, bak_file)
            logger.info(f" ├── Created backup of pre-migration config.yaml at: {bak_file}")
        except Exception as e:
            logger.warning(f" ├── Could not create backup at {bak_file}: {e}")

    tmp_file = target.with_suffix(".tmp")
    try:
        with tmp_file.open("w", encoding="utf-8") as f:
            f.writelines(updated_lines)
        tmp_file.replace(target)
        logger.info(f" └── [✓] Successfully migrated {target}.")
        return True
    except Exception as e:
        logger.error(f" └── [!] Failed writing migrated config.yaml: {e}")
        tmp_file.unlink(missing_ok=True)
        return False


def migrate_legacy_options_files(config_path: Path | str, options_dir: Path | str) -> int:
    """
    Renames legacy `<owner>_options.json` files to `<owner>_options_<channel>.json`
    using the channels configured in config.yaml when the channel-suffixed file is absent.
    """
    cfg_path = Path(config_path)
    opt_root = Path(options_dir)
    if not cfg_path.is_file() or not opt_root.is_dir():
        return 0

    try:
        with cfg_path.open("r", encoding="utf-8") as f:
            raw = f.readlines()
    except Exception as e:
        logger.warning(f"Failed reading {cfg_path} for options migration: {e}")
        return 0

    # Parse both active and commented package blocks so disabled apps keep their options too
    package_entries: list[dict[str, Any]] = []
    try:
        conf = yaml.safe_load("".join(raw)) or {}
        for item in conf.get("packages") or conf.get("apps") or []:
            if isinstance(item, dict):
                package_entries.append(item)
    except Exception as e:
        logger.warning(f"Failed parsing {cfg_path} for active options migration: {e}")

    # Also inspect commented package blocks under packages:
    apps_start = next((i for i, l in enumerate(raw) if _PACKAGES_HEADER_RE.match(l)), -1)
    if apps_start != -1:
        active_pkgs = {str(p.get("package_name") or p.get("package") or "").strip() for p in package_entries}
        block_buf: list[str] = []
        in_commented = False
        for line in raw[apps_start + 1 :]:
            if line.strip() and not line.startswith((" ", "\t")) and not line.lstrip().startswith("#") and _TOP_LEVEL_KEY_RE.match(line):
                break
            m = _PKG_START_RE.match(line)
            if m:
                if in_commented and block_buf:
                    try:
                        parsed = yaml.safe_load("".join(block_buf))
                        if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
                            pkg_name = str(parsed[0].get("package_name") or parsed[0].get("package") or "").strip()
                            if pkg_name and pkg_name not in active_pkgs:
                                package_entries.append(parsed[0])
                    except Exception:
                        pass
                block_buf = []
                in_commented = line.lstrip().startswith("#")
            if in_commented:
                block_buf.append(re.sub(r"^(\s*)#\s?", r"\1", line))
        if in_commented and block_buf:
            try:
                parsed = yaml.safe_load("".join(block_buf))
                if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
                    pkg_name = str(parsed[0].get("package_name") or parsed[0].get("package") or "").strip()
                    if pkg_name and pkg_name not in active_pkgs:
                        package_entries.append(parsed[0])
            except Exception:
                pass

    migrated = 0
    for pkg_entry in package_entries:
        pkg = str(pkg_entry.get("package_name") or pkg_entry.get("package") or "").strip()
        if not pkg:
            continue
        app_opt_dir = opt_root / pkg
        if not app_opt_dir.is_dir():
            continue

        for repo in pkg_entry.get("repos") or []:
            if isinstance(repo, dict):
                url = str(repo.get("url") or "").strip()
                channel = "pre-release" if repo.get("pre-release") else "latest"
            elif isinstance(repo, str):
                url = repo.strip()
                channel = "latest"
            else:
                continue

            owner = _extract_repo_owner(url)
            if not owner:
                continue

            legacy_file = app_opt_dir / f"{owner}_options.json"
            target_file = app_opt_dir / f"{owner}_options_{channel}.json"
            if legacy_file.is_file() and not target_file.is_file():
                try:
                    legacy_file.replace(target_file)
                    logger.info(f" ├── Migrated legacy options: {pkg}/{legacy_file.name} -> {target_file.name}")
                    migrated += 1
                except Exception as e:
                    logger.warning(f" ├── Failed migrating {legacy_file}: {e}")

    return migrated


def migrate_all(config_path: Path | str, options_dir: Path | str, backup: bool = True) -> None:
    """Runs config.yaml and legacy options file migrations in sequence."""
    migrate_config_yaml(config_path, backup=backup)
    migrate_legacy_options_files(config_path, options_dir)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="Migrate AutoMorph config.yaml and options filenames to per-repo channel format.")
    parser.add_argument("--config", "-c", type=Path, help="Path to config.yaml")
    parser.add_argument("--options-dir", "-o", type=Path, help="Path to options directory")
    parser.add_argument("--no-backup", action="store_true", help="Skip creating config.yaml.bak")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    cfg = args.config or (root / "tools" / "automorph-data" / "config.yaml")
    opts = args.options_dir or (root / "tools" / "automorph-data" / "options")
    migrate_all(cfg, opts, backup=not args.no_backup)
