"""
Safe YAML configuration manager for AutoMorph using ruamel.yaml.
Preserves existing comments, whitespace, and formatting across round-trip edits.
Supports parsing both active and disabled (commented-out) apps, app toggling,
and attaching patch audit results from apps/patched/<package>/<version>/result.json.
"""

from __future__ import annotations

from datetime import datetime
import json
import logging
import os
import sys
from pathlib import Path
import re
import shutil
import time
from typing import Any
from dotenv import load_dotenv
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq

logger = logging.getLogger("automorph.config")

PROJECT_ROOT = Path(os.getenv("AUTOMORPH_ROOT", Path(__file__).resolve().parent.parent.parent))
if (PROJECT_ROOT / ".env").is_file():
    load_dotenv(PROJECT_ROOT / ".env")

CONFIG_PATH = PROJECT_ROOT / "tools" / "automorph-data" / "config.yaml"
BACKUP_PATH = CONFIG_PATH.parent / "config.yaml.bak"
ORIGINAL_DIR = PROJECT_ROOT / "apps" / "original"
PATCHED_DIR = PROJECT_ROOT / "apps" / "patched"
OPTIONS_DIR = CONFIG_PATH.parent / "options"
STATE_DIR = PROJECT_ROOT / "tools" / "automorph-data" / "state"
PATCHED_JSON_PATH = STATE_DIR / "patched.json"

DEFAULTS_DIR = PROJECT_ROOT / "defaults"
DEFAULT_CONFIG_PATH = DEFAULTS_DIR / "config.yaml"
DEFAULT_SOURCES_PATH = DEFAULTS_DIR / "app_sources.yaml"
SOURCES_PATH = CONFIG_PATH.parent / "app_sources.yaml"


def _extract_repo_owner(repo_url: str) -> str:
    """Extracts a clean repository owner / vendor identifier from a repo URL."""
    if not repo_url or not isinstance(repo_url, str):
        return ""
    repo_url = repo_url.strip()
    match = re.search(r"https?://[^/]+/([^/]+)/", repo_url)
    if match:
        return match.group(1)
    parts = repo_url.strip("/").split("/")
    if len(parts) >= 2:
        return parts[-2]
    return repo_url


def load_patched_registry() -> dict[str, Any]:
    """
    Loads tools/automorph-data/state/patched.json containing the registry
    of successfully patched packages, versions, and applied patches.
    """
    target = PATCHED_JSON_PATH
    if not target.is_file():
        alt = PROJECT_ROOT / "tools" / "state" / "patched.json"
        if alt.is_file():
            target = alt
        else:
            return {}
    try:
        with target.open("r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception as e:
        logger.debug(f"Error loading patched.json: {e}")
        return {}


def ensure_config_exists() -> Path:
    """
    Ensures tools/automorph-data directory, config.yaml, and app_sources.yaml exist.
    If missing or empty, auto-seeds them from the defaults/ template directory.
    """
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)

    # 1. Seed config.yaml if missing or 0 bytes
    if not CONFIG_PATH.is_file() or CONFIG_PATH.stat().st_size == 0:
        if DEFAULT_CONFIG_PATH.is_file():
            shutil.copy2(DEFAULT_CONFIG_PATH, CONFIG_PATH)
            logger.info(f"Initialized config.yaml from {DEFAULT_CONFIG_PATH}")
        else:
            with CONFIG_PATH.open("w", encoding="utf-8") as f:
                f.write("packages:\n")
            logger.info("Initialized minimal config.yaml")

    # 2. Seed app_sources.yaml if missing or 0 bytes
    if not SOURCES_PATH.is_file() or SOURCES_PATH.stat().st_size == 0:
        if DEFAULT_SOURCES_PATH.is_file():
            shutil.copy2(DEFAULT_SOURCES_PATH, SOURCES_PATH)
            logger.info(f"Initialized app_sources.yaml from {DEFAULT_SOURCES_PATH}")

    return CONFIG_PATH


def get_current_timezone(tz_name: str | None = None):
    """Returns a ZoneInfo object for the specified or configured timezone, falling back to None."""
    if tz_name is None:
        tz_name = os.getenv("TZ", "Etc/UTC")
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(str(tz_name).strip())
    except Exception:
        return None


def apply_timezone(tz_name: str | None = None) -> str:
    """
    Applies the configured or given timezone to os.environ['TZ'] and invokes time.tzset().
    Validates timezone name using zoneinfo.ZoneInfo, falling back to Etc/UTC if invalid.
    Returns the resolved active timezone string.
    """
    if tz_name is None:
        try:
            _, data = load_config_raw()
            tz_val = data.get("timezone")
        except Exception:
            tz_val = None
        if tz_val is None:
            tz_val = os.getenv("TZ", "Etc/UTC")
        tz_name = str(tz_val).strip()

    resolved_tz = "Etc/UTC"
    if tz_name:
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo(tz_name)
            resolved_tz = tz_name
        except Exception as e:
            logger.warning(f"Invalid timezone '{tz_name}', falling back to Etc/UTC: {e}")
            resolved_tz = "Etc/UTC"

    os.environ["TZ"] = resolved_tz
    if hasattr(time, "tzset"):
        try:
            time.tzset()
            logger.info(f"System timezone successfully set to: {resolved_tz}")
        except Exception as e:
            logger.warning(f"Failed to execute time.tzset() for {resolved_tz}: {e}")

    return resolved_tz


def get_yaml_instance() -> YAML:
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.indent(mapping=2, sequence=4, offset=2)
    return yaml


def create_backup() -> Path | None:
    if not CONFIG_PATH.is_file():
        return None
    try:
        shutil.copy2(CONFIG_PATH, BACKUP_PATH)
        logger.info(f"Created config backup at {BACKUP_PATH}")
        return BACKUP_PATH
    except Exception as e:
        logger.error(f"Failed to create config backup: {e}")
        return None


def load_config_raw() -> tuple[YAML, CommentedMap]:
    ensure_config_exists()
    yaml = get_yaml_instance()
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        data = yaml.load(f)
    if data is None:
        data = CommentedMap()
    return yaml, data


def save_config_raw(yaml: YAML, data: CommentedMap) -> None:
    create_backup()
    # Direct in-place write preserves Linux Docker single-file inode bind mounts
    with CONFIG_PATH.open("w", encoding="utf-8") as f:
        yaml.dump(data, f)
    logger.info("Saved changes to config.yaml safely.")


def save_raw_lines(lines: list[str], backup: bool = True) -> None:
    if backup:
        create_backup()
    content = "".join(lines)
    # Direct in-place write preserves Linux Docker single-file inode bind mounts
    with CONFIG_PATH.open("w", encoding="utf-8") as f:
        f.write(content)
    logger.info("Saved raw lines to config.yaml safely.")

def _extract_patch_details(item: Any) -> tuple[str, str]:
    """Extracts a normalized (patch_name, reason) tuple from raw patch result entry."""
    if isinstance(item, str):
        return item.strip(), "Patch failed during execution"
    if not isinstance(item, dict):
        return "Patch", str(item)

    raw_name = (
        item.get("name")
        or item.get("patch")
        or item.get("patchName")
        or item.get("patch_name")
        or item.get("title")
        or item.get("id")
    )
    if isinstance(raw_name, dict):
        raw_name = raw_name.get("name") or raw_name.get("title")

    name_str = str(raw_name).strip() if raw_name else ""
    reason_str = str(
        item.get("reason")
        or item.get("error")
        or item.get("message")
        or item.get("exception")
        or "Patch failed during execution"
    ).strip()

    # If patch name is generic, deduce it from the fingerprint/class name
    if not name_str or name_str.lower() in ("patch", "unknown patch", "unknown", "failed patch"):
        fp_match = re.search(r"([a-zA-Z0-9_]+)Fingerprint", reason_str)
        if fp_match:
            name_str = re.sub(r"([a-z])([A-Z])", r"\1 \2", fp_match.group(1))
        else:
            patch_match = re.search(r"patches\.[a-zA-Z0-9_.]+\.([a-zA-Z0-9_]+)(?:Patch)?", reason_str)
            if patch_match:
                name_str = re.sub(r"([a-z])([A-Z])", r"\1 \2", patch_match.group(1).removesuffix("Patch"))
            else:
                name_str = "Failed Patch"

    return name_str, reason_str


def _extract_applied_repos(raw_repos: Any) -> list[str]:
    """Returns applied repository URLs from either a nested repo-channel dict or a legacy list."""
    if not isinstance(raw_repos, dict):
        return list(raw_repos)

    applied: list[str] = []
    for repo, channels in raw_repos.items():
        if not isinstance(channels, dict):
            applied.append(repo)
            continue
        for details in channels.values():
            if not isinstance(details, dict) or details.get("applied", True):
                applied.append(repo)
                break
    return applied


def get_last_patch_result(package: str, patched_registry: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """
    Retrieves latest patch status for a package.
    Primary Fast Path: Uses tools/automorph-data/state/patched.json for successfully built apps,
    eliminating redundant options parsing, result.json inspection, and disk crawls.
    Fallback Path: Reads package_runs/<package>.json, last_run_report.json, and result.json on disk
    for failure diagnostics or unindexed legacy builds.
    """
    # 1. Check for run report: package-specific report first, then last_run_report.json
    pkg_run_file = PROJECT_ROOT / "tools" / "automorph-data" / "state" / "package_runs" / f"{package}.json"
    last_report_file = PROJECT_ROOT / "tools" / "automorph-data" / "state" / "logs" / "last_run_report.json"

    report_timestamp = 0.0
    report_attempts: list[dict[str, Any]] = []
    report_fail_info: dict[str, Any] | None = None
    report_succ_info: dict[str, Any] | None = None
    winning_strategy = None
    winning_attempt_idx = None

    # Load from package_runs/<pkg>.json if available
    if pkg_run_file.is_file():
        try:
            with pkg_run_file.open("r", encoding="utf-8") as f:
                pkg_data = json.load(f)
            report_timestamp = float(pkg_data.get("timestamp") or 0.0)
            if pkg_data.get("status") == "success":
                report_succ_info = pkg_data
            else:
                report_fail_info = pkg_data
            report_attempts = list(pkg_data.get("attempts") or [])
            winning_strategy = pkg_data.get("strategy")
            winning_attempt_idx = pkg_data.get("attempt")
        except Exception as e:
            logger.debug(f"Error reading {pkg_run_file}: {e}")

    # Fallback to last_run_report.json if pkg_run_file was not found or if last_run_report is newer
    if last_report_file.is_file():
        try:
            with last_report_file.open("r", encoding="utf-8") as f:
                rep_data = json.load(f)
            lr_timestamp = float(rep_data.get("timestamp") or 0.0)
            failures_map = rep_data.get("failures") or {}
            success_map = rep_data.get("success") or {}
            if lr_timestamp >= report_timestamp:
                if package in failures_map:
                    report_timestamp = lr_timestamp
                    report_fail_info = failures_map[package]
                    report_succ_info = None
                    report_attempts = list(report_fail_info.get("attempts") or [])
                    winning_strategy = None
                    winning_attempt_idx = None
                elif package in success_map:
                    report_timestamp = lr_timestamp
                    report_succ_info = success_map[package]
                    report_fail_info = None
                    report_attempts = list(report_succ_info.get("attempts") or [])
                    winning_strategy = report_succ_info.get("strategy")
                    winning_attempt_idx = report_succ_info.get("attempt")
        except Exception as e:
            logger.debug(f"Error reading {last_report_file}: {e}")

    # 2. Fast Path: Check tools/automorph-data/state/patched.json
    if patched_registry is None:
        patched_registry = load_patched_registry()

    pkg_entry = patched_registry.get(package)
    valid_versions: list[tuple[float, str, dict[str, Any], Path]] = []
    if isinstance(pkg_entry, dict):
        for ver_name, ver_info in pkg_entry.items():
            if not isinstance(ver_info, dict):
                continue
            file_meta = ver_info.get("file", {}) if isinstance(ver_info.get("file"), dict) else {}
            loc_str = str(file_meta.get("location") or ver_info.get("location") or "")
            loc = Path(loc_str) if loc_str else None
            if not loc or not loc.is_file():
                # Fallback to standard app location if path moved
                candidate = PATCHED_DIR / package / ver_name / f"{package}_{ver_name}_patched.apk"
                if candidate.is_file():
                    loc = candidate
            if loc and loc.is_file():
                meta_dict = ver_info.get("metadata", {}) if isinstance(ver_info.get("metadata"), dict) else {}
                t_str = meta_dict.get("time") or ver_info.get("time", "")
                t_val = 0.0
                if t_str:
                    try:
                        t_val = datetime.strptime(t_str, "%Y-%m-%d %H:%M:%S").timestamp()
                    except Exception:
                        t_val = loc.stat().st_mtime
                else:
                    t_val = loc.stat().st_mtime
                valid_versions.append((t_val, ver_name, ver_info, loc))

    if valid_versions:
        valid_versions.sort(key=lambda x: x[0], reverse=True)
        best_time, best_ver, best_info, best_loc = valid_versions[0]
        has_newer_failure = (report_fail_info is not None and report_timestamp > best_time)

        # If there is no more recent failure, return the fast-path result directly!
        if not has_newer_failure:
            patch_data = best_info.get("patch", {}) if isinstance(best_info.get("patch"), dict) else {}
            applied_dict = patch_data.get("applied_patches") or best_info.get("applied_patches") or {}
            patch_owners = {}
            norm_applied = []
            for p_name, r_val in applied_dict.items():
                r_url = r_val.get("repo") if isinstance(r_val, dict) else r_val
                owner = _extract_repo_owner(r_url)
                patch_owners[p_name] = owner
                norm_applied.append({
                    "name": str(p_name).strip(),
                    "owner": owner,
                    "options": None,
                })

            strat = patch_data.get("strat") or best_info.get("strat", 1)
            strat_num = int(strat) if str(strat).isdigit() else 1
            strat_name = "Strategy 1 (All Repos)" if strat_num == 1 else "Strategy 2 (Version-Compatible)"
            attempt_num = patch_data.get("attempt") or best_info.get("attempt", 1)
            attempt_val = int(attempt_num) if str(attempt_num).isdigit() else 1
            raw_repos = patch_data.get("repos") or best_info.get("repos") or []
            repos = [str(r).strip() for r in _extract_applied_repos(raw_repos) if str(r).strip()]

            detailed_attempts = []
            if report_attempts:
                for idx, att in enumerate(report_attempts):
                    att_ver = str(att.get("version") or att.get("target_version") or best_ver)
                    att_strat = att.get("strategy") or att.get("run") or 1
                    att_strat_name = att.get("strategy_name") or ("Strategy 1 (All Repos)" if att_strat == 1 else "Strategy 2 (Version-Compatible)")
                    att_status = att.get("status") or ("success" if idx == len(report_attempts) - 1 else "failed")
                    detailed_attempts.append({
                        "attempt_number": idx + 1,
                        "version": att_ver,
                        "strategy": att_strat,
                        "strategy_name": att_strat_name,
                        "stage": att.get("stage") or "Morphe Patching",
                        "reason": att.get("reason") or "",
                        "status": att_status,
                        "repos": [str(r).strip() for r in (att.get("repos") or repos) if str(r).strip()],
                        "applied_patches": norm_applied if att_status == "success" else [],
                        "failed_patches": [],
                        "applied_count": len(norm_applied) if att_status == "success" else 0,
                        "failed_count": 0,
                    })
            else:
                detailed_attempts.append({
                    "attempt_number": attempt_val,
                    "version": best_ver,
                    "strategy": strat_num,
                    "strategy_name": strat_name,
                    "stage": "Morphe Patching",
                    "reason": "",
                    "status": "success",
                    "repos": repos,
                    "applied_patches": norm_applied,
                    "failed_patches": [],
                    "applied_count": len(norm_applied),
                    "failed_count": 0,
                })

            effective_time = max(best_time, report_timestamp)
            tz = get_current_timezone()
            dt = datetime.fromtimestamp(effective_time, tz=tz) if effective_time else datetime.now(tz=tz)

            return {
                "version": best_ver,
                "status": "success",
                "is_pipeline_failure": False,
                "failure_stage": "Pipeline",
                "failure_reason": "",
                "total_attempts": len(detailed_attempts),
                "winning_strategy": strat_num,
                "winning_strategy_name": strat_name,
                "winning_attempt_number": attempt_val,
                "download_url": f"/repo/files/{package}/{best_ver}/{best_loc.name}",
                "apk_name": best_loc.name,
                "attempts": detailed_attempts,
                "patch_owners": patch_owners,
                "applied_patches": norm_applied,
                "failed_patches": [],
                "applied_count": len(norm_applied),
                "failed_count": 0,
                "sha256": (best_info.get("file", {}).get("sha256") if isinstance(best_info.get("file"), dict) else None) or best_info.get("sha256"),
                "timestamp": int(effective_time),
                "timestamp_formatted": dt.strftime("%b %d, %H:%M"),
            }

    # 3. Fallback Path: Build patch -> repo owner map from options/<package>/*.json
    patch_owners: dict[str, str] = {}
    options_app_dir = PROJECT_ROOT / "tools" / "automorph-data" / "options" / package
    if options_app_dir.is_dir():
        for opt_file in options_app_dir.glob("*_options_*.json"):
            if "_merge_options" in opt_file.name:
                continue
            owner = re.sub(r"_options_(latest|pre-release)\.json$", "", opt_file.name)
            try:
                with opt_file.open("r", encoding="utf-8") as f:
                    opt_data = json.load(f)
                patches_dict = {}
                if isinstance(opt_data, list) and opt_data and isinstance(opt_data[-1], dict):
                    patches_dict = opt_data[-1].get("patches", {})
                elif isinstance(opt_data, dict):
                    patches_dict = opt_data.get("patches", {})
                for p_name in patches_dict.keys():
                    patch_owners[p_name] = owner
            except Exception:
                pass

    # 3. Read all version result.json files on disk
    pkg_dir = PATCHED_DIR / package
    version_results: dict[str, dict[str, Any]] = {}
    candidate_results: list[tuple[float, str, Path]] = []

    if pkg_dir.is_dir():
        try:
            for ver_entry in pkg_dir.iterdir():
                if ver_entry.is_dir():
                    res_file = ver_entry / "result.json"
                    apk_file = ver_entry / f"{package}_{ver_entry.name}_patched.apk"
                    mtime = 0.0
                    if res_file.is_file():
                        mtime = res_file.stat().st_mtime
                    elif apk_file.is_file():
                        mtime = apk_file.stat().st_mtime

                    if mtime > 0.0:
                        candidate_results.append((mtime, ver_entry.name, res_file))

                    if res_file.is_file():
                        try:
                            with res_file.open("r", encoding="utf-8") as f:
                                rdata = json.load(f)

                            raw_applied = rdata.get("appliedPatches") or []
                            raw_failed = rdata.get("failedPatches") or []
                            steps = rdata.get("stepResults") or rdata.get("patchingSteps") or []
                            ver = ver_entry.name
                            pkg_ver = str(rdata.get("packageVersion") or ver_entry.name)

                            norm_applied = []
                            for p in raw_applied:
                                if isinstance(p, dict):
                                    pname = p.get("name") or p.get("patch") or p.get("patchName") or p.get("title") or "Patch"
                                    if isinstance(pname, dict):
                                        pname = pname.get("name") or pname.get("title")
                                    norm_applied.append({
                                        "name": str(pname).strip(),
                                        "options": p.get("options") or None,
                                        "owner": patch_owners.get(str(pname).strip()) or ""
                                    })
                                elif isinstance(p, str) and p.strip():
                                    norm_applied.append({
                                        "name": p.strip(),
                                        "options": None,
                                        "owner": patch_owners.get(p.strip()) or ""
                                    })

                            norm_failed = []
                            for p in raw_failed:
                                pname, preason = _extract_patch_details(p)
                                norm_failed.append({
                                    "name": pname,
                                    "reason": preason,
                                    "owner": patch_owners.get(pname) or ""
                                })

                            steps_succeeded = all(s.get("success", False) for s in steps) if steps else True
                            has_applied = len(norm_applied) > 0
                            has_failed = len(norm_failed) > 0

                            if not steps_succeeded or (not has_applied and has_failed):
                                vstatus = "failed"
                            elif has_applied and has_failed:
                                vstatus = "partial"
                            else:
                                vstatus = "success"

                            v_entry = {
                                "version": ver,
                                "package_version": pkg_ver,
                                "status": vstatus,
                                "applied_patches": norm_applied,
                                "failed_patches": norm_failed,
                                "applied_count": len(norm_applied),
                                "failed_count": len(norm_failed),
                                "steps": steps,
                                "mtime": mtime,
                            }
                            version_results[ver] = v_entry
                            if pkg_ver and pkg_ver != ver:
                                version_results[pkg_ver] = v_entry
                        except Exception as e:
                            logger.debug(f"Error parsing result.json for {package}/{ver_entry.name}: {e}")
        except Exception as e:
            logger.debug(f"Error scanning patched dir for {package}: {e}")

    # Sort candidate results newest first
    candidate_results.sort(key=lambda x: x[0], reverse=True)
    latest_apk_mtime = candidate_results[0][0] if candidate_results else 0.0

    # 4. Construct enriched attempts list
    detailed_attempts: list[dict[str, Any]] = []

    if report_attempts:
        for idx, att in enumerate(report_attempts):
            att_ver = str(att.get("version") or att.get("target_version") or "target")
            att_strat = att.get("strategy") or att.get("run") or 1
            att_strat_name = att.get("strategy_name") or ("Strategy 1 (All Repos)" if att_strat == 1 else "Strategy 2 (Version-Compatible)")
            att_stage = att.get("stage") or "Morphe Patching"
            att_reason = att.get("reason") or ""
            att_status = att.get("status")
            att_repos = att.get("repos") or (report_fail_info.get("applied_repos") if report_fail_info else None) or []

            clean_repos = [str(r).strip() for r in att_repos if str(r).strip()]

            # Determine attempt status
            if not att_status:
                if att_reason:
                    att_status = "failed"
                elif report_succ_info and idx == len(report_attempts) - 1:
                    att_status = "success"
                else:
                    att_status = "failed"

            att_applied = []
            att_failed = []

            if att_status == "success":
                # Winning attempt has applied patches from result.json on disk
                if att_ver in version_results:
                    vr = version_results[att_ver]
                    att_applied = vr["applied_patches"]
                    att_failed = vr["failed_patches"]
            else:
                # Failed attempt
                if att_ver in version_results and version_results[att_ver]["status"] == "failed":
                    att_failed = version_results[att_ver]["failed_patches"]
                if not att_failed and att_reason:
                    pname, preason = _extract_patch_details({"name": "Patch Failure", "reason": att_reason})
                    att_failed = [{"name": pname, "reason": preason, "owner": ""}]

            detailed_attempts.append({
                "attempt_number": idx + 1,
                "version": att_ver,
                "strategy": att_strat,
                "strategy_name": att_strat_name,
                "stage": att_stage,
                "reason": att_reason,
                "status": att_status,
                "repos": clean_repos,
                "applied_patches": att_applied,
                "failed_patches": att_failed,
                "applied_count": len(att_applied),
                "failed_count": len(att_failed),
            })

        # If the run succeeded overall, append the winning build as the successful final attempt
        if report_succ_info:
            has_success = any(a.get("status") == "success" for a in detailed_attempts)
            if not has_success:
                dest_str = str(report_succ_info.get("dest") or "")
                winning_ver = "latest"
                if dest_str:
                    try:
                        winning_ver = Path(dest_str).parent.name
                    except Exception:
                        pass
                if winning_ver in ("latest", package) and candidate_results:
                    winning_ver = candidate_results[0][1]

                winning_strat = report_succ_info.get("strategy") or 1
                winning_strat_num = int(winning_strat) if str(winning_strat).isdigit() else 2
                winning_strat_name = "Strategy 1 (All Repos)" if winning_strat_num == 1 else "Strategy 2 (Version-Compatible)"
                winning_repos = [str(r).strip() for r in (report_succ_info.get("applied_repos") or []) if str(r).strip()]

                vr = version_results.get(winning_ver, {})
                win_applied = vr.get("applied_patches") or []
                win_failed = vr.get("failed_patches") or []

                detailed_attempts.append({
                    "attempt_number": len(detailed_attempts) + 1,
                    "version": winning_ver,
                    "strategy": winning_strat_num,
                    "strategy_name": winning_strat_name,
                    "stage": "Morphe Patching",
                    "reason": "",
                    "status": "success",
                    "repos": winning_repos,
                    "applied_patches": win_applied,
                    "failed_patches": win_failed,
                    "applied_count": len(win_applied),
                    "failed_count": len(win_failed),
                })
    elif candidate_results:
        # Fallback when no run report exists: treat the newest valid build on disk as 1 installed build
        mtime, ver, _ = candidate_results[0]
        vr = version_results.get(ver, {})
        vstatus = vr.get("status", "failed")
        detailed_attempts.append({
            "attempt_number": 1,
            "version": ver,
            "strategy": 1,
            "strategy_name": "Installed Build",
            "stage": "Verification",
            "reason": "",
            "status": vstatus,
            "repos": [],
            "applied_patches": vr.get("applied_patches", []),
            "failed_patches": vr.get("failed_patches", []),
            "applied_count": vr.get("applied_count", 0),
            "failed_count": vr.get("failed_count", 0),
        })

    if not detailed_attempts and not candidate_results:
        return None

    # 5. Determine winning attempt for card title and direct download link
    winning_attempt = next((a for a in reversed(detailed_attempts) if a.get("status") == "success"), None)

    if winning_attempt:
        card_version = winning_attempt["version"]
        card_status = "success"
        card_primary = winning_attempt
    else:
        card_primary = detailed_attempts[-1] if detailed_attempts else {}
        card_version = card_primary.get("version") or (candidate_results[0][1] if candidate_results else "latest")
        card_status = "failed" if (report_fail_info or detailed_attempts) else "success"

    # Direct download link for the succeeded version
    download_url = None
    apk_name = None
    apk_file = PATCHED_DIR / package / card_version / f"{package}_{card_version}_patched.apk"
    if apk_file.is_file():
        download_url = f"/repo/files/{package}/{card_version}/{package}_{card_version}_patched.apk"
        apk_name = f"{package}_{card_version}_patched.apk"
    elif candidate_results:
        for _, cver, _ in candidate_results:
            capk = PATCHED_DIR / package / cver / f"{package}_{cver}_patched.apk"
            if capk.is_file():
                download_url = f"/repo/files/{package}/{cver}/{package}_{cver}_patched.apk"
                apk_name = f"{package}_{cver}_patched.apk"
                break

    effective_time = max(report_timestamp, latest_apk_mtime)
    tz = get_current_timezone()
    dt = datetime.fromtimestamp(effective_time, tz=tz) if effective_time else datetime.now(tz=tz)

    return {
        "version": card_version,
        "status": card_status,
        "is_pipeline_failure": (card_status == "failed" and card_primary.get("stage") not in ("Morphe Patching", None)),
        "failure_stage": card_primary.get("stage", "Pipeline"),
        "failure_reason": card_primary.get("reason", ""),
        "total_attempts": len(detailed_attempts),
        "winning_strategy": card_primary.get("strategy") if card_status == "success" else None,
        "winning_strategy_name": card_primary.get("strategy_name") if card_status == "success" else None,
        "winning_attempt_number": card_primary.get("attempt_number") if card_status == "success" else None,
        "download_url": download_url,
        "apk_name": apk_name,
        "attempts": detailed_attempts,
        "patch_owners": patch_owners,
        "applied_patches": card_primary.get("applied_patches", []),
        "failed_patches": card_primary.get("failed_patches", []),
        "applied_count": card_primary.get("applied_count", 0),
        "failed_count": card_primary.get("failed_count", 0),
        "timestamp": int(effective_time),
        "timestamp_formatted": dt.strftime("%b %d, %H:%M"),
    }


def _find_apps_blocks(lines: list[str]) -> tuple[int, int, list[dict[str, Any]]]:
    """
    Finds the packages: (or legacy apps:) section and extracts all app blocks (both active and commented).
    Returns (apps_start_idx, apps_end_idx, list_of_blocks).
    Each block is a dict: {
        "package": str,
        "start": int,
        "end": int,
        "is_commented": bool,
    }
    """
    apps_start_idx = -1
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("packages:") or stripped.startswith("apps:"):
            apps_start_idx = i
            break
    if apps_start_idx == -1:
        return -1, len(lines), []

    pkg_pattern = re.compile(r"^\s*(?:#\s*)?-\s+(?:package_name|package):\s*([^\s#]+)")
    # A true top-level section key is an unindented string ending with ':' (e.g. 'tailscale:', 'email:')
    # NOT starting with '#' (comments) and NOT indented with spaces or tabs.
    top_key_pattern = re.compile(r"^[a-zA-Z0-9_-]+:\s*(?:#.*)?$")

    blocks: list[dict[str, Any]] = []
    current_block: dict[str, Any] | None = None
    apps_end_idx = len(lines)

    for i in range(apps_start_idx + 1, len(lines)):
        line = lines[i]

        # Check if an unindented, non-comment top-level key begins (excluding empty lines)
        if line.strip() and not line.startswith(" ") and not line.startswith("\t") and not line.lstrip().startswith("#"):
            if top_key_pattern.match(line):
                apps_end_idx = i
                if current_block is not None:
                    current_block["end"] = i
                    blocks.append(current_block)
                    current_block = None
                break

        m = pkg_pattern.match(line)
        if m:
            if current_block is not None:
                current_block["end"] = i
                blocks.append(current_block)
            current_block = {
                "package": m.group(1).strip(),
                "start": i,
                "end": len(lines),
                "is_commented": line.lstrip().startswith("#"),
            }

    if current_block is not None:
        current_block["end"] = apps_end_idx
        blocks.append(current_block)

    return apps_start_idx, apps_end_idx, blocks


def get_configured_packages() -> set[str]:
    """Return packages still listed in the dashboard, including disabled ones."""
    try:
        with CONFIG_PATH.open("r", encoding="utf-8") as f:
            _, _, blocks = _find_apps_blocks(f.readlines())
    except FileNotFoundError:
        return set()
    return {block["package"].strip("'\"") for block in blocks}


def get_apps_list() -> list[dict[str, Any]]:
    """
    Returns all configured apps/packages from config.yaml in order of appearance,
    including both active apps (enabled=True) and commented-out apps (enabled=False),
    with their latest patch audit result attached.
    """
    if not CONFIG_PATH.is_file():
        return []

    try:
        yaml, data = load_config_raw()
    except Exception:
        yaml = get_yaml_instance()
        data = {}

    raw_active_apps = data.get("packages") or data.get("apps") or []
    active_apps_map: dict[str, dict[str, Any]] = {}
    for item in raw_active_apps:
        if isinstance(item, dict):
            pkg = str(item.get("package_name") or item.get("package") or "").strip()
            if pkg:
                active_apps_map[pkg] = item

    results: list[dict[str, Any]] = []
    seen_packages: set[str] = set()
    patched_registry = load_patched_registry()
    global_arch = str(data.get("architecture") or "arm64-v8a").strip()

    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        lines = f.readlines()

    apps_start_idx, apps_end_idx, blocks = _find_apps_blocks(lines)
    if apps_start_idx == -1:
        # Fallback to just active apps if no packages/apps section recognized
        for pkg, item in active_apps_map.items():
            results.append(_format_app_entry(pkg, item, is_enabled=True, patched_registry=patched_registry, global_arch=global_arch))
        return results

    for block in blocks:
        pkg = block["package"]
        if not pkg or pkg in seen_packages:
            continue
        seen_packages.add(pkg)

        is_enabled = not block["is_commented"]
        if is_enabled and pkg in active_apps_map:
            item = active_apps_map[pkg]
            results.append(_format_app_entry(pkg, item, is_enabled=True, patched_registry=patched_registry, global_arch=global_arch))
        else:
            # Parse block lines by stripping comment markers
            block_lines = lines[block["start"]:block["end"]]
            uncommented = []
            for l in block_lines:
                uncommented.append(re.sub(r"^(\s*)#\s?", r"\1", l))
            try:
                parsed_block = yaml.load("".join(uncommented))
                if isinstance(parsed_block, list) and len(parsed_block) > 0 and isinstance(parsed_block[0], dict):
                    item = parsed_block[0]
                elif isinstance(parsed_block, dict):
                    item = parsed_block
                else:
                    item = {"package_name": pkg}
            except Exception:
                item = {"package_name": pkg}

            results.append(_format_app_entry(pkg, item, is_enabled=is_enabled, patched_registry=patched_registry, global_arch=global_arch))

    return results


def _format_app_entry(
    pkg: str,
    item: dict[str, Any],
    is_enabled: bool,
    patched_registry: dict[str, Any] | None = None,
    global_arch: str = "arm64-v8a",
) -> dict[str, Any]:
    raw_repos = item.get("repos") or []
    repos: list[str] = []
    repo_channels: dict[str, str] = {}
    for r in raw_repos:
        if isinstance(r, dict):
            url = str(r.get("url") or "").strip()
            if url:
                repos.append(url)
                repo_channels[url] = "pre-release" if r.get("pre-release") else "latest"

    aliases = item.get("patch_aliases") or []
    raw_override = item.get("override_arch") or item.get("arch") or None
    override_arch = str(raw_override).strip() if raw_override else None

    return {
        "package": pkg,
        "package_name": pkg,
        "repos": repos,
        "repo_channels": repo_channels,
        "patch_aliases": list(aliases) if isinstance(aliases, list) else [],
        "enabled": is_enabled,
        "override_arch": override_arch,
        "architecture": override_arch or global_arch,
        "last_result": get_last_patch_result(pkg, patched_registry=patched_registry),
    }


def toggle_app_enabled(package: str, enabled: bool) -> bool:
    """
    Enables or disables an app in config.yaml by commenting or uncommenting
    its YAML block in-place, preserving ordering, comments, and structure.
    """
    package = package.strip()
    if not CONFIG_PATH.is_file():
        return False

    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        lines = f.readlines()

    apps_start_idx, apps_end_idx, blocks = _find_apps_blocks(lines)
    target_block = None
    for b in blocks:
        if b["package"] == package:
            target_block = b
            break

    if not target_block:
        return False

    start_idx = target_block["start"]
    end_idx = target_block["end"]

    # Trim trailing blank lines from the block
    while end_idx > start_idx and not lines[end_idx - 1].strip():
        end_idx -= 1

    new_lines = []
    for i in range(start_idx, end_idx):
        line = lines[i]
        if enabled:
            # Uncomment line: remove leading '# ' or '#' after indentation
            if re.match(r"^\s*#", line):
                uncommented = re.sub(r"^(\s*)#\s?", r"\1", line)
                new_lines.append(uncommented)
            else:
                new_lines.append(line)
        else:
            # Comment line: prefix with '  # ' or '# '
            if re.match(r"^\s*#", line):
                new_lines.append(line)
            elif line.strip():
                if line.startswith("  "):
                    new_lines.append("  # " + line[2:])
                else:
                    new_lines.append("# " + line)
            else:
                new_lines.append(line)

    lines[start_idx:end_idx] = new_lines
    save_raw_lines(lines)
    return True


def ensure_app_enabled(package: str) -> bool:
    """
    Ensures the specified app is enabled (uncommented) in config.yaml.
    If the app exists and is currently commented out, it uncomments it in-place.
    Returns True if the app was previously commented and is now uncommented, False otherwise.
    """
    package = package.strip()
    if not CONFIG_PATH.is_file():
        return False

    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        lines = f.readlines()

    _, _, blocks = _find_apps_blocks(lines)
    for b in blocks:
        if b["package"] == package:
            if b["is_commented"]:
                return toggle_app_enabled(package, True)
            return False

    return False



def add_or_update_app(app_data: dict[str, Any]) -> dict[str, Any]:
    """
    Safely adds a new app or updates an existing app in config.yaml under packages:.
    Places new active apps cleanly inside the active packages section above commented apps
    and section headers, preserving all existing comments and formatting.
    """
    package = (app_data.get("package_name") or app_data.get("package") or "").strip()
    if not package:
        raise ValueError("App package name is required.")

    raw_repos = app_data.get("repos") or []
    repo_channels = app_data.get("repo_channels") or {}
    repo_entries: list[tuple[str, bool]] = []
    for r in raw_repos:
        if isinstance(r, dict):
            url = str(r.get("url") or "").strip()
            if url:
                repo_entries.append((url, bool(r.get("pre-release"))))
        elif isinstance(r, str) and r.strip():
            url = r.strip()
            repo_entries.append((url, repo_channels.get(url) == "pre-release"))

    patch_aliases = app_data.get("patch_aliases") or []

    # Determine architecture override
    raw_arch = app_data.get("override_arch") or app_data.get("architecture")
    selected_arch = str(raw_arch).strip() if raw_arch else None

    # Load global architecture to know if selected_arch differs
    try:
        _, data = load_config_raw()
        global_arch = str(data.get("architecture") or "arm64-v8a").strip()
    except Exception:
        global_arch = "arm64-v8a"

    # Format the new app YAML block
    new_block_lines = [f"  - package_name: {package}\n"]
    if selected_arch and selected_arch.lower() not in ("", "default", "none", "null") and selected_arch != global_arch:
        new_block_lines.append(f"    override_arch: {selected_arch}\n")
    if repo_entries:
        new_block_lines.append("    repos:\n")
        for url, is_pre in repo_entries:
            new_block_lines.append(f"      - url: {url}\n")
            new_block_lines.append(f"        pre-release: {is_pre}\n")
    if patch_aliases:
        new_block_lines.append("    patch_aliases:\n")
        for item in patch_aliases:
            if isinstance(item, dict):
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                new_block_lines.append(f"      - name: {name}\n")
                raw_aliases = item.get("aliases") or []
                if isinstance(raw_aliases, str):
                    raw_aliases = [raw_aliases]
                cleaned = [str(a).strip() for a in raw_aliases if str(a).strip()]
                if cleaned:
                    new_block_lines.append("        aliases:\n")
                    for a in cleaned:
                        new_block_lines.append(f"          - {a}\n")
    new_block_lines.append("\n")

    ensure_config_exists()

    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        lines = f.readlines()

    apps_start_idx, apps_end_idx, blocks = _find_apps_blocks(lines)
    if apps_start_idx == -1:
        lines.append("\npackages:\n")
        lines.extend(new_block_lines)
        save_raw_lines(lines)
        return {"action": "added", "package": package, "entry": app_data}

    # Check if this package already exists in blocks
    existing_block = None
    for b in blocks:
        if b["package"] == package:
            existing_block = b
            break

    if existing_block:
        start_idx = existing_block["start"]
        end_idx = existing_block["end"]
        while end_idx > start_idx and not lines[end_idx - 1].strip():
            end_idx -= 1
        lines[start_idx:end_idx] = new_block_lines
        action = "updated"
    else:
        # Insert as active app in the active apps region
        active_blocks = [b for b in blocks if not b["is_commented"]]
        if active_blocks:
            last_active = active_blocks[-1]
            insert_idx = last_active["end"]
            while insert_idx > last_active["start"] and not lines[insert_idx - 1].strip():
                insert_idx -= 1
            lines[insert_idx:insert_idx] = ["\n"] + new_block_lines
        elif blocks:
            # If all existing blocks are commented, insert before the first block
            insert_idx = blocks[0]["start"]
            lines[insert_idx:insert_idx] = new_block_lines + ["\n"]
        else:
            # No blocks at all, insert right after packages:
            insert_idx = apps_start_idx + 1
            lines[insert_idx:insert_idx] = new_block_lines

        action = "added"

    save_raw_lines(lines)
    return {"action": action, "package": package, "entry": app_data}


def delete_app(package: str) -> bool:
    package = package.strip()
    if not CONFIG_PATH.is_file():
        return False

    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        lines = f.readlines()

    apps_start_idx, apps_end_idx, blocks = _find_apps_blocks(lines)
    target_block = None
    for b in blocks:
        if b["package"] == package:
            target_block = b
            break

    if not target_block:
        return False

    start_idx = target_block["start"]
    end_idx = target_block["end"]
    while end_idx > start_idx and not lines[end_idx - 1].strip():
        end_idx -= 1
    if end_idx < len(lines) and not lines[end_idx].strip():
        end_idx += 1

    del lines[start_idx:end_idx]
    save_raw_lines(lines)
    return True


def _resolve_app_storage_root(config_key: str, default_dir: Path) -> Path:
    """Resolves a package storage directory from config.yaml, falling back to default_dir."""
    target = default_dir
    try:
        _, data = load_config_raw()
        raw_loc = data.get(config_key) if isinstance(data, dict) else None
        if raw_loc and str(raw_loc).strip():
            candidate = Path(str(raw_loc).strip())
            target = candidate if candidate.is_absolute() else (PROJECT_ROOT / candidate)
    except Exception:
        pass
    return target.resolve()


def resolve_original_root() -> Path:
    """Resolves the configured unpatched/original APK directory."""
    return _resolve_app_storage_root("unpatched_app_location", ORIGINAL_DIR)


def resolve_patched_root() -> Path:
    """Resolves the configured patched APK directory."""
    return _resolve_app_storage_root("patched_app_location", PATCHED_DIR)


def _safe_package_subdir(root_dir: Path, package: str) -> Path:
    """Resolves `<root_dir>/<package>` and guarantees it stays strictly inside `root_dir`."""
    cleaned = package.strip()
    if not cleaned or "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        raise ValueError(f"Invalid package name: '{package}'")
    root_resolved = root_dir.resolve()
    candidate = (root_resolved / cleaned).resolve()
    candidate.relative_to(root_resolved)
    if candidate == root_resolved:
        raise ValueError(f"Invalid package subdir for '{package}'")
    return candidate


def _dir_stats(directory: Path) -> tuple[int, int]:
    """Returns `(file_count, total_bytes)` for all files under `directory`."""
    if not directory.is_dir():
        return 0, 0
    file_count = 0
    total_bytes = 0
    for entry in directory.rglob("*"):
        try:
            if entry.is_file():
                file_count += 1
                total_bytes += entry.stat().st_size
        except OSError:
            pass
    return file_count, total_bytes


def is_app_configured(package: str) -> bool:
    """Returns True if `package` has an active or commented block in config.yaml."""
    package = package.strip()
    if not CONFIG_PATH.is_file():
        return False
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        lines = f.readlines()
    _, _, blocks = _find_apps_blocks(lines)
    return any(b["package"] == package for b in blocks)


def get_package_artifact_stats(package: str) -> dict[str, Any]:
    """Inspects on-disk artifacts and state entries belonging to a single package."""
    orig_dir = _safe_package_subdir(resolve_original_root(), package)
    patched_dir = _safe_package_subdir(resolve_patched_root(), package)
    opts_dir = _safe_package_subdir(OPTIONS_DIR, package)

    orig_count, orig_bytes = _dir_stats(orig_dir)
    patched_count, patched_bytes = _dir_stats(patched_dir)
    opts_count, opts_bytes = _dir_stats(opts_dir)

    registry = load_patched_registry()
    in_patched_registry = package in registry

    pkg_run_file = STATE_DIR / "package_runs" / f"{package}.json"
    has_run_state = pkg_run_file.is_file()

    return {
        "config": {
            "exists": is_app_configured(package),
            "has_run_state": has_run_state,
        },
        "original": {
            "exists": orig_dir.is_dir(),
            "file_count": orig_count,
            "total_bytes": orig_bytes,
        },
        "patched": {
            "exists": patched_dir.is_dir() or in_patched_registry,
            "dir_exists": patched_dir.is_dir(),
            "in_registry": in_patched_registry,
            "file_count": patched_count,
            "total_bytes": patched_bytes,
        },
        "options": {
            "exists": opts_dir.is_dir(),
            "file_count": opts_count,
            "total_bytes": opts_bytes,
        },
        "has_run_state": has_run_state,
    }


def delete_package_dir(root_dir: Path, package: str) -> tuple[bool, int]:
    """Deletes `<root_dir>/<package>` if present and returns `(existed, freed_bytes)`."""
    target = _safe_package_subdir(root_dir, package)
    if not target.exists():
        return False, 0
    _, freed_bytes = _dir_stats(target)
    if target.is_dir():
        shutil.rmtree(target)
    else:
        freed_bytes = target.stat().st_size
        target.unlink(missing_ok=True)
    return True, freed_bytes


def remove_package_from_patched_json(package: str) -> bool:
    """Removes `package` from patched.json if present. Returns True if modified."""
    target = PATCHED_JSON_PATH
    if not target.is_file():
        alt = PROJECT_ROOT / "tools" / "state" / "patched.json"
        if alt.is_file():
            target = alt
        else:
            return False

    try:
        with target.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        logger.warning(f"Failed reading {target} for removal of {package}: {e}")
        return False

    if not isinstance(data, dict) or package not in data:
        return False

    data.pop(package, None)
    with target.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    return True


def _load_patched_json_target() -> tuple[Path | None, dict[str, Any]]:
    """Returns `(path, parsed_dict)` for patched.json if present."""
    target = PATCHED_JSON_PATH
    if not target.is_file():
        alt = PROJECT_ROOT / "tools" / "state" / "patched.json"
        if alt.is_file():
            target = alt
        else:
            return None, {}
    try:
        with target.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return target, (data if isinstance(data, dict) else {})
    except Exception as e:
        logger.warning(f"Failed reading {target}: {e}")
        return target, {}


def get_patched_path_impact(rel_parts: tuple[str, ...], target_path: Path) -> list[dict[str, str]]:
    """
    Determines which `(package, version)` entries in `patched.json` are backed by
    a relative path inside `apps/patched/` (e.g. `<pkg>`, `<pkg>/<ver>`, or `<pkg>/<ver>/<apk>`).
    """
    if not rel_parts:
        return []
    _, registry = _load_patched_json_target()
    pkg = rel_parts[0]
    versions = registry.get(pkg)
    if not isinstance(versions, dict) or not versions:
        return []

    affected: list[dict[str, str]] = []
    if len(rel_parts) == 1:
        for ver in versions.keys():
            affected.append({"package": pkg, "version": str(ver)})
        return affected

    ver_part = rel_parts[1]
    if len(rel_parts) == 2:
        if ver_part in versions:
            affected.append({"package": pkg, "version": ver_part})
        return affected

    # File or nested path inside `<pkg>/<ver>/...`
    if target_path.is_file():
        resolved_target = target_path.resolve()
        for ver_name, info in versions.items():
            if not isinstance(info, dict):
                continue
            file_info = info.get("file", {}) if isinstance(info.get("file"), dict) else {}
            loc_str = str(file_info.get("location") or info.get("location") or "")
            file_name = str(file_info.get("file_name") or "")
            matches_loc = False
            if loc_str:
                try:
                    matches_loc = Path(loc_str).resolve() == resolved_target
                except OSError:
                    matches_loc = False
            matches_rel = (str(ver_name) == ver_part and file_name == target_path.name)
            if matches_loc or matches_rel:
                affected.append({"package": pkg, "version": str(ver_name)})
    return affected


def remove_versions_from_patched_json(affected: list[dict[str, str]]) -> tuple[bool, list[str]]:
    """
    Removes specific `{package, version}` entries from `patched.json`, popping any
    package whose versions dict becomes empty. Returns `(modified, emptied_packages)`.
    """
    if not affected:
        return False, []
    target, data = _load_patched_json_target()
    if target is None or not data:
        return False, []

    modified = False
    emptied_packages: list[str] = []
    for item in affected:
        pkg = item.get("package", "")
        ver = item.get("version", "")
        pkg_versions = data.get(pkg)
        if isinstance(pkg_versions, dict) and ver in pkg_versions:
            pkg_versions.pop(ver, None)
            modified = True
            if not pkg_versions:
                data.pop(pkg, None)
                if pkg not in emptied_packages:
                    emptied_packages.append(pkg)

    if modified:
        with target.open("w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    return modified, emptied_packages


def cleanup_package_run_state(package: str) -> dict[str, bool]:
    """Removes per-package run report and prunes stale entries from last_run_report.json."""
    pkg_run_removed = False
    last_report_updated = False

    pkg_run_file = STATE_DIR / "package_runs" / f"{package}.json"
    if pkg_run_file.is_file():
        try:
            pkg_run_file.unlink()
            pkg_run_removed = True
        except OSError as e:
            logger.warning(f"Failed removing {pkg_run_file}: {e}")

    last_report_file = STATE_DIR / "logs" / "last_run_report.json"
    if last_report_file.is_file():
        try:
            with last_report_file.open("r", encoding="utf-8") as f:
                rep = json.load(f)
            if isinstance(rep, dict):
                changed = False
                for section in ("success", "failures"):
                    bucket = rep.get(section)
                    if isinstance(bucket, dict) and package in bucket:
                        bucket.pop(package, None)
                        changed = True
                if changed:
                    with last_report_file.open("w", encoding="utf-8") as f:
                        json.dump(rep, f, indent=2)
                    last_report_updated = True
        except Exception as e:
            logger.warning(f"Failed pruning {package} from {last_report_file}: {e}")

    return {
        "package_run_removed": pkg_run_removed,
        "last_report_updated": last_report_updated,
    }


def cleanup_package_options(package: str) -> dict[str, Any]:
    """Deletes `options/<package>` and removes matching keys from options_checksum.json."""
    dir_removed, freed_bytes = delete_package_dir(OPTIONS_DIR, package)
    checksums_updated = False

    checksum_file = STATE_DIR / "options_checksum.json"
    if checksum_file.is_file():
        try:
            with checksum_file.open("r", encoding="utf-8") as f:
                checksums = json.load(f)
            if isinstance(checksums, dict):
                prefix = f"{package}/"
                to_delete = [k for k in checksums if isinstance(k, str) and k.startswith(prefix)]
                if to_delete:
                    for k in to_delete:
                        checksums.pop(k, None)
                    with checksum_file.open("w", encoding="utf-8") as f:
                        json.dump(checksums, f, indent=2, sort_keys=True)
                    checksums_updated = True
        except Exception as e:
            logger.warning(f"Failed pruning {package} from {checksum_file}: {e}")

    return {
        "dir_removed": dir_removed,
        "freed_bytes": freed_bytes,
        "checksums_updated": checksums_updated,
    }


def get_patch_repos() -> list[str]:
    _, data = load_config_raw()
    repos = data.get("patch_repos") or []
    return [str(r).strip() for r in repos if str(r).strip()]


def add_patch_repo(repo_url: str) -> bool:
    repo_url = repo_url.strip()
    if not repo_url:
        return False
    yaml, data = load_config_raw()
    if "patch_repos" not in data or data["patch_repos"] is None:
        data["patch_repos"] = CommentedSeq()

    repos = data["patch_repos"]
    if repo_url in repos:
        return False

    repos.append(repo_url)
    save_config_raw(yaml, data)
    return True


def _normalize_repo_url(repo_url: str) -> str:
    """Normalizes a repository URL by stripping whitespace, outer quotes, and trailing slashes."""
    cleaned = repo_url.strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ("'", '"'):
        cleaned = cleaned[1:-1].strip()
    return cleaned.rstrip("/")


def _remove_repo_from_package_block(
    block_lines: list[str],
    is_commented: bool,
    target_url: str,
) -> tuple[list[str], bool]:
    """Removes matching `{url, pre-release}` entries from a single package block."""
    new_lines: list[str] = []
    in_repos = False
    repos_header_idx: int | None = None
    repos_indent: int | None = None
    repos_has_remaining_items = False
    repos_removed_here = False
    skip_item_indent: int | None = None
    block_changed = False

    def _finalize_repos_header() -> None:
        nonlocal in_repos, repos_header_idx, repos_indent, repos_has_remaining_items, repos_removed_here
        if in_repos and repos_removed_here and not repos_has_remaining_items and repos_header_idx is not None:
            del new_lines[repos_header_idx]
        in_repos = False
        repos_header_idx = None
        repos_indent = None
        repos_has_remaining_items = False
        repos_removed_here = False

    for line in block_lines:
        if not line.strip():
            new_lines.append(line)
            continue

        line_is_comment = line.lstrip().startswith("#")
        if not is_commented and line_is_comment:
            # Preserve comments inside active blocks; track commented `- url:` so we don't drop `repos:` above them.
            if in_repos and re.match(r"^\s*#\s*-\s+url\s*:", line):
                repos_has_remaining_items = True
            new_lines.append(line)
            continue
        if is_commented and not line_is_comment:
            new_lines.append(line)
            continue

        effective = re.sub(r"^(\s*)#\s?", r"\1", line) if is_commented else line
        indent = len(effective) - len(effective.lstrip(" "))

        if skip_item_indent is not None:
            if indent > skip_item_indent:
                block_changed = True
                continue
            skip_item_indent = None

        if in_repos and repos_indent is not None:
            if indent <= repos_indent:
                _finalize_repos_header()
            else:
                url_match = re.match(r"^\s*-\s+url\s*:\s*(.+?)(?:\s+#.*)?\s*$", effective)
                if url_match:
                    candidate_url = _normalize_repo_url(url_match.group(1))
                    if candidate_url == target_url:
                        skip_item_indent = indent
                        repos_removed_here = True
                        block_changed = True
                        continue
                    repos_has_remaining_items = True
                elif re.match(r"^\s*-\s+", effective):
                    repos_has_remaining_items = True

        if not in_repos and re.match(r"^\s*repos\s*:\s*(?:#.*)?$", effective):
            in_repos = True
            repos_header_idx = len(new_lines)
            repos_indent = indent
            repos_has_remaining_items = False
            repos_removed_here = False

        new_lines.append(line)

    _finalize_repos_header()
    return new_lines, block_changed


def _remove_repo_from_package_blocks(lines: list[str], target_url: str) -> tuple[list[str], bool]:
    """Removes matching `{url, pre-release}` repo entries from all package blocks in config.yaml."""
    apps_start_idx, _, blocks = _find_apps_blocks(lines)
    if apps_start_idx == -1 or not blocks:
        return lines, False

    any_changed = False
    updated_lines: list[str] = list(lines[: blocks[0]["start"]])

    for idx, block in enumerate(blocks):
        start = block["start"]
        end = block["end"]
        migrated_block, block_changed = _remove_repo_from_package_block(
            lines[start:end],
            is_commented=block["is_commented"],
            target_url=target_url,
        )
        if block_changed:
            any_changed = True
        updated_lines.extend(migrated_block)
        next_start = blocks[idx + 1]["start"] if idx + 1 < len(blocks) else len(lines)
        if end < next_start:
            updated_lines.extend(lines[end:next_start])

    return updated_lines, any_changed


def delete_patch_repo(repo_url: str) -> bool:
    """Removes a repository URL from top-level `patch_repos` and all `packages[].repos` entries."""
    target_url = _normalize_repo_url(repo_url)
    if not target_url:
        return False

    yaml, data = load_config_raw()
    removed_from_global = False
    repos = data.get("patch_repos")
    if repos:
        filtered = [r for r in repos if _normalize_repo_url(str(r)) != target_url]
        if len(filtered) < len(repos):
            data["patch_repos"] = filtered
            save_config_raw(yaml, data)
            removed_from_global = True

    removed_from_packages = False
    if CONFIG_PATH.is_file():
        with CONFIG_PATH.open("r", encoding="utf-8") as f:
            lines = f.readlines()
        updated_lines, removed_from_packages = _remove_repo_from_package_blocks(lines, target_url)
        if removed_from_packages:
            save_raw_lines(updated_lines, backup=not removed_from_global)

    return removed_from_global or removed_from_packages


def get_full_config() -> dict[str, Any]:
    apps_list = get_apps_list()
    settings = get_all_settings()
    sys_settings = settings.get("system", {})
    tunnels_settings = settings.get("tunnels", {})
    ts_url = tunnels_settings.get("tailscale", {}).get("base_url", "")

    return {
        **sys_settings,
        "patch_repos": get_patch_repos(),
        "packages": apps_list,
        "apps": apps_list,
        "tailscale": {"base_url": ts_url},
        "tunnels": tunnels_settings,
        "system": sys_settings,
        "email": settings.get("email", {}),
    }


def get_all_settings() -> dict[str, Any]:
    """
    Returns consolidated system, tunnel, and email settings from config.yaml
    with optional environment variable fallback defaults.
    """
    _, data = load_config_raw()

    email_data = data.get("email") or {}
    ts_data = data.get("tailscale") if isinstance(data.get("tailscale"), dict) else {}
    ts_url = str(
        os.getenv("TAILSCALE_FUNNEL_URL")
        or os.getenv("TAILSCALE_URL")
        or os.getenv("TAILSCALE_BASE_URL")
        or ts_data.get("base_url")
        or ""
    ).strip()

    raw_schedule = data.get("schedule_time")
    if raw_schedule is None:
        raw_schedule = os.getenv("SCHEDULE_TIME", "03:00")
    schedule_time = str(raw_schedule).strip()

    raw_startup = data.get("run_on_startup")
    if raw_startup is None:
        raw_startup = os.getenv("RUN_ON_STARTUP", "false")
    if isinstance(raw_startup, bool):
        run_on_startup = raw_startup
    else:
        run_on_startup = str(raw_startup).lower() in ("true", "1", "yes")

    raw_tz = data.get("timezone")
    if raw_tz is None:
        raw_tz = os.getenv("TZ", "Etc/UTC")
    timezone = str(raw_tz).strip()

    raw_max_logs = data.get("max_logs")
    if raw_max_logs is None:
        raw_max_logs = os.getenv("MAX_LOGS", 5)
    try:
        max_logs = int(raw_max_logs)
    except (ValueError, TypeError):
        max_logs = 5

    raw_max_orig = data.get("max_original_packages")
    try:
        max_original_packages = int(raw_max_orig) if raw_max_orig is not None else None
    except (ValueError, TypeError):
        max_original_packages = None

    raw_max_patched = data.get("max_patched_packages")
    try:
        max_patched_packages = int(raw_max_patched) if raw_max_patched is not None else None
    except (ValueError, TypeError):
        max_patched_packages = None

    scripts_dir = str(PROJECT_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import dispatcher
    import morphe_cli

    cli_version = morphe_cli.get_installed_cli_version(PROJECT_ROOT)
    formatted_cli_version = f"v{cli_version.lstrip('v')}" if cli_version else "Not Installed"

    available_endpoints = dispatcher.get_all_ingress_endpoints(data)
    resolved_endpoints = dispatcher.resolve_tunnel_endpoints(data)
    active_base_url = resolved_endpoints[0]["base_url"] if resolved_endpoints else "http://localhost:8080"
    active_endpoint_id = resolved_endpoints[0]["id"] if resolved_endpoints else "local"

    saved_preferred = str(data.get("preferred_endpoint") or "").strip().lower()
    is_auto_preferred = not saved_preferred or saved_preferred == "auto"
    effective_preferred = saved_preferred if not is_auto_preferred else "auto"

    raw_custom = data.get("custom_base_url") or data.get("base_url")
    if raw_custom is None:
        raw_custom = os.getenv("BASE_URL") or os.getenv("EXTERNAL_URL") or ""
    custom_base_url = str(raw_custom).strip()

    return {
        "system": {
            "architecture": str(data.get("architecture") or "arm64-v8a"),
            "striplibs": bool(data.get("striplibs", True)),
            "low_spec_mode": bool(data.get("low_spec_mode", True)),
            "schedule_time": schedule_time,
            "run_on_startup": run_on_startup,
            "timezone": timezone,
            "cli_version": formatted_cli_version,
            "morphe_cli_version": formatted_cli_version,
            "max_logs": max_logs,
            "max_original_packages": max_original_packages,
            "max_patched_packages": max_patched_packages,
            "preferred_endpoint": effective_preferred,
            "saved_preferred_endpoint": "auto" if is_auto_preferred else saved_preferred,
            "active_endpoint_id": active_endpoint_id,
            "custom_base_url": custom_base_url,
            "base_url": active_base_url,
            "active_base_url": active_base_url,
            "available_endpoints": available_endpoints,
        },
        "tunnels": {
            "tailscale": {
                "base_url": ts_url,
            },
        },
        "email": {
            "enabled": bool(email_data.get("enabled")),
            "smtp_server": str(email_data.get("smtp_server") or "smtp.gmail.com"),
            "smtp_port": int(email_data.get("smtp_port") or 587),
            "use_tls": bool(email_data.get("use_tls", True)),
            "use_ssl": bool(email_data.get("use_ssl")),
            "sender_name": str(email_data.get("sender_name") or "AutoMorph"),
            "sender_email": str(email_data.get("sender_email") or ""),
            "recipients": [str(r).strip() for r in (email_data.get("recipients") or []) if str(r).strip()],
            "subject_prefix": str(email_data.get("subject_prefix") or "[AutoMorph]"),
            "attach_result_json": bool(email_data.get("attach_result_json")),
            "layout_mode": str(email_data.get("layout_mode") or "auto"),
            "compact_threshold": int(email_data.get("compact_threshold") or 15),
        },
    }


def update_system_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Updates system/build settings and schedule/tz/startup triggers in config.yaml."""
    yaml, data = load_config_raw()

    if "architecture" in settings and settings["architecture"] is not None:
        data["architecture"] = str(settings["architecture"]).strip()
    if "striplibs" in settings and settings["striplibs"] is not None:
        data["striplibs"] = bool(settings["striplibs"])
    if "low_spec_mode" in settings and settings["low_spec_mode"] is not None:
        data["low_spec_mode"] = bool(settings["low_spec_mode"])
    if "schedule_time" in settings and settings["schedule_time"] is not None:
        data["schedule_time"] = str(settings["schedule_time"]).strip()
    if "run_on_startup" in settings and settings["run_on_startup"] is not None:
        data["run_on_startup"] = bool(settings["run_on_startup"])
    if "timezone" in settings and settings["timezone"] is not None:
        tz_str = str(settings["timezone"]).strip()
        data["timezone"] = tz_str
        apply_timezone(tz_str)
    if "max_logs" in settings and settings["max_logs"] is not None:
        try:
            val = int(settings["max_logs"])
            if val >= 0:
                data["max_logs"] = val
        except (ValueError, TypeError):
            pass
    if "max_original_packages" in settings:
        try:
            val = int(settings["max_original_packages"]) if settings["max_original_packages"] is not None else None
            data["max_original_packages"] = val if (val is not None and val > 0) else None
        except (ValueError, TypeError):
            data["max_original_packages"] = None

    if "max_patched_packages" in settings:
        try:
            val = int(settings["max_patched_packages"]) if settings["max_patched_packages"] is not None else None
            data["max_patched_packages"] = val if (val is not None and val > 0) else None
        except (ValueError, TypeError):
            data["max_patched_packages"] = None

    if "preferred_endpoint" in settings:
        pref = str(settings["preferred_endpoint"]).strip().lower() if settings["preferred_endpoint"] else "auto"
        data["preferred_endpoint"] = pref

    if "custom_base_url" in settings or "base_url" in settings:
        raw_val = settings.get("custom_base_url") if "custom_base_url" in settings else settings.get("base_url")
        val = str(raw_val).strip() if raw_val is not None else ""
        data.pop("base_url", None)
        if val:
            data["custom_base_url"] = val
            os.environ["BASE_URL"] = val
        else:
            data["custom_base_url"] = None
            os.environ.pop("BASE_URL", None)

        env_file = PROJECT_ROOT / ".env"
        if env_file.is_file():
            try:
                from dotenv import set_key
                set_key(str(env_file), "BASE_URL", val)
            except Exception as e:
                logger.warning(f"Could not write BASE_URL to .env: {e}")

    save_config_raw(yaml, data)

    if PATCHED_JSON_PATH.is_file():
        try:
            scripts_dir = str(PROJECT_ROOT / "scripts")
            if scripts_dir not in sys.path:
                sys.path.insert(0, scripts_dir)
            import dispatcher
            import manager
            endpoints = dispatcher.resolve_tunnel_endpoints(data)
            active_base_url = endpoints[0]["base_url"] if endpoints else "http://localhost:8080"
            manager.build_all_jsons(STATE_DIR, PATCHED_JSON_PATH, active_base_url)
        except Exception as e:
            logger.warning(f"Could not rebuild Obtainium/FDroid JSONs after settings update: {e}")

    return get_all_settings()["system"]


def update_tunnels_settings(tunnels: dict[str, Any]) -> dict[str, Any]:
    """Updates Tailscale Funnel settings in .env."""
    if isinstance(tunnels, dict) and "tailscale" in tunnels and isinstance(tunnels["tailscale"], dict):
        ts_data = tunnels["tailscale"]
        if "base_url" in ts_data:
            val = str(ts_data["base_url"]).strip() if ts_data["base_url"] is not None else ""
            os.environ["TAILSCALE_FUNNEL_URL"] = val
            env_file = PROJECT_ROOT / ".env"
            if env_file.is_file():
                try:
                    from dotenv import set_key
                    set_key(str(env_file), "TAILSCALE_FUNNEL_URL", val)
                except Exception as e:
                    logger.warning(f"Could not write TAILSCALE_FUNNEL_URL to .env: {e}")

    return get_all_settings()["tunnels"]


def update_email_settings(email_data: dict[str, Any]) -> dict[str, Any]:
    """Updates email dispatcher settings in config.yaml."""
    yaml, data = load_config_raw()
    if "email" not in data or not isinstance(data["email"], dict):
        data["email"] = CommentedMap()

    email_map = data["email"]

    if "enabled" in email_data and email_data["enabled"] is not None:
        email_map["enabled"] = bool(email_data["enabled"])
    if "smtp_server" in email_data and email_data["smtp_server"] is not None:
        email_map["smtp_server"] = str(email_data["smtp_server"]).strip()
    if "smtp_port" in email_data and email_data["smtp_port"] is not None:
        email_map["smtp_port"] = int(email_data["smtp_port"])
    if "use_tls" in email_data and email_data["use_tls"] is not None:
        email_map["use_tls"] = bool(email_data["use_tls"])
    if "use_ssl" in email_data and email_data["use_ssl"] is not None:
        email_map["use_ssl"] = bool(email_data["use_ssl"])
    if "sender_name" in email_data and email_data["sender_name"] is not None:
        email_map["sender_name"] = str(email_data["sender_name"]).strip()
    if "sender_email" in email_data and email_data["sender_email"] is not None:
        email_map["sender_email"] = str(email_data["sender_email"]).strip()
    if "recipients" in email_data and email_data["recipients"] is not None:
        raw_recipients = email_data["recipients"]
        if isinstance(raw_recipients, str):
            raw_recipients = [r.strip() for r in raw_recipients.replace(";", ",").split(",") if r.strip()]
        email_map["recipients"] = [str(r).strip() for r in raw_recipients if str(r).strip()]
    if "subject_prefix" in email_data and email_data["subject_prefix"] is not None:
        email_map["subject_prefix"] = str(email_data["subject_prefix"]).strip()
    email_map.pop("calculate_checksum", None)
    email_map.pop("include_checksum", None)
    if "attach_result_json" in email_data and email_data["attach_result_json"] is not None:
        email_map["attach_result_json"] = bool(email_data["attach_result_json"])
    if "layout_mode" in email_data and email_data["layout_mode"] is not None:
        email_map["layout_mode"] = str(email_data["layout_mode"]).strip().lower()
    if "compact_threshold" in email_data and email_data["compact_threshold"] is not None:
        email_map["compact_threshold"] = int(email_data["compact_threshold"])

    save_config_raw(yaml, data)
    return get_all_settings()["email"]


def send_test_email(override: dict[str, Any] | None = None, recipient: str | None = None) -> dict[str, Any]:
    """
    Sends a test email to verify SMTP host, port, TLS/SSL encryption, and credentials.
    """
    import smtplib
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    from email.utils import formatdate, make_msgid

    settings = get_all_settings()
    email_conf = dict(settings["email"])
    if override:
        email_conf.update(override)

    smtp_server = str(email_conf.get("smtp_server") or "").strip()
    smtp_port = int(email_conf.get("smtp_port") or 587)
    use_tls = bool(email_conf.get("use_tls", True))
    use_ssl = bool(email_conf.get("use_ssl", False))
    sender_name = str(email_conf.get("sender_name") or "AutoMorph").strip()
    sender_email = str(email_conf.get("sender_email") or "").strip()
    username = str(
        email_conf.get("username")
        or (os.getenv(email_conf.get("username_env")) if email_conf.get("username_env") else None)
        or os.getenv("SMTP_USERNAME")
        or os.getenv("SMTP_USER")
        or sender_email
    ).strip()
    password = str(
        email_conf.get("password")
        or (os.getenv(email_conf.get("password_env")) if email_conf.get("password_env") else None)
        or os.getenv("SMTP_PASSWORD")
        or os.getenv("SMTP_PASS")
        or ""
    ).strip()

    target_recipients: list[str] = []
    if recipient and recipient.strip():
        target_recipients = [recipient.strip()]
    elif email_conf.get("recipients"):
        raw_recipients = email_conf["recipients"]
        if isinstance(raw_recipients, str):
            raw_recipients = [r.strip() for r in raw_recipients.replace(";", ",").split(",") if r.strip()]
        target_recipients = [str(r).strip() for r in raw_recipients if str(r).strip()]
    elif sender_email:
        target_recipients = [sender_email]

    if not smtp_server:
        raise ValueError("SMTP Server host is missing.")
    if not sender_email:
        raise ValueError("Sender email address is missing.")
    if not target_recipients:
        raise ValueError("No recipient specified for test email.")

    tz = get_current_timezone()
    now_dt = datetime.now(tz=tz) if tz else datetime.now()
    now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    subject = f"{email_conf.get('subject_prefix', '[AutoMorph]').strip()} 🧪 SMTP Test Notification ({now_str})"

    html_content = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #0d0e12; color: #f3f4f6; margin: 0; padding: 20px; }}
  .card {{ max-width: 560px; margin: 0 auto; background: #14161d; border: 1px solid #1f2330; border-radius: 14px; overflow: hidden; box-shadow: 0 8px 24px rgba(0,0,0,0.5); }}
  .header {{ background: linear-gradient(135deg, #4A7FC8 0%, #20CFCE 100%); padding: 20px 24px; color: #fff; }}
  .title {{ font-size: 20px; font-weight: 700; margin: 0; }}
  .body {{ padding: 24px; font-size: 14px; line-height: 1.6; }}
  .badge {{ display: inline-block; background: rgba(16, 185, 129, 0.2); color: #34d399; padding: 4px 10px; border-radius: 9999px; font-weight: 600; font-size: 12px; margin-bottom: 16px; border: 1px solid rgba(16, 185, 129, 0.3); }}
  .info-table {{ width: 100%; border-collapse: collapse; margin-top: 16px; font-size: 13px; }}
  .info-table td {{ padding: 8px 12px; border-bottom: 1px solid rgba(255,255,255,0.06); }}
  .info-table td.label {{ color: #9ca3af; width: 35%; font-weight: 500; }}
  .info-table td.val {{ color: #f3f4f6; font-family: monospace; }}
  .footer {{ padding: 16px 24px; border-top: 1px solid rgba(255,255,255,0.06); font-size: 12px; color: #6b7280; text-align: center; }}
</style>
</head>
<body>
  <div class="card">
    <div class="header">
      <div class="title">⚡ AutoMorph SMTP Test</div>
    </div>
    <div class="body">
      <div class="badge">✓ SMTP Connection Successful</div>
      <p style="margin: 0 0 12px 0; color: #e5e7eb;">This test notification confirms that your AutoMorph email dispatcher configuration and SMTP credentials are fully functional.</p>
      
      <table class="info-table">
        <tr>
          <td class="label">SMTP Server:</td>
          <td class="val">{smtp_server}:{smtp_port}</td>
        </tr>
        <tr>
          <td class="label">Security:</td>
          <td class="val">{'Direct SSL' if use_ssl else ('STARTTLS' if use_tls else 'None')}</td>
        </tr>
        <tr>
          <td class="label">Sender:</td>
          <td class="val">{sender_name} &lt;{sender_email}&gt;</td>
        </tr>
        <tr>
          <td class="label">Authenticated As:</td>
          <td class="val">{username or '(anonymous)'}</td>
        </tr>
        <tr>
          <td class="label">Timestamp:</td>
          <td class="val">{now_str}</td>
        </tr>
      </table>
    </div>
    <div class="footer">
      AutoMorph Control Center • Automated Dispatcher Test
    </div>
  </div>
</body>
</html>"""

    text_content = f"""AutoMorph SMTP Test
=======================
✓ SMTP Connection Successful!

This test message confirms that your AutoMorph email dispatcher configuration and SMTP credentials are functioning properly.

- Server: {smtp_server}:{smtp_port}
- Security: {'Direct SSL' if use_ssl else ('STARTTLS' if use_tls else 'None')}
- Sender: {sender_name} <{sender_email}>
- Authenticated As: {username or '(anonymous)'}
- Timestamp: {now_str}
"""

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"{sender_name} <{sender_email}>"
    msg["To"] = ", ".join(target_recipients)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=smtp_server if "." in smtp_server else "patcher.local")
    msg.attach(MIMEText(text_content, "plain", "utf-8"))
    msg.attach(MIMEText(html_content, "html", "utf-8"))

    if use_ssl:
        server = smtplib.SMTP_SSL(smtp_server, smtp_port, timeout=20)
    else:
        server = smtplib.SMTP(smtp_server, smtp_port, timeout=20)

    try:
        if use_tls and not use_ssl:
            server.starttls()
        if username and password:
            server.login(username, password)
        server.send_message(msg, from_addr=sender_email, to_addrs=target_recipients)
        return {
            "success": True,
            "message": f"Test email successfully sent to {', '.join(target_recipients)} via {smtp_server}:{smtp_port}",
        }
    except Exception as e:
        logger.error(f"SMTP Test Error: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
        }
    finally:
        try:
            server.quit()
        except Exception:
            pass


def _clean_repo_slug(repo_url: str) -> str:
    """Normalizes a GitHub/GitLab repository URL into an owner/repo slug."""
    if not repo_url or not isinstance(repo_url, str):
        return ""
    cleaned = repo_url.strip().rstrip("/")
    cleaned = re.sub(r"^https?://[^/]+/", "", cleaned)
    return cleaned[:-4] if cleaned.endswith(".git") else cleaned


def _format_duration_short(duration: float | int | str | None) -> str:
    """Formats seconds into a compact human-readable duration string."""
    if duration is None or duration == "":
        return "--"
    try:
        total_sec = max(0, int(round(float(duration))))
        mins, secs = divmod(total_sec, 60)
        hours, mins = divmod(mins, 60)
        if hours > 0:
            return f"{hours}h {mins}m {secs}s"
        if mins > 0:
            return f"{mins}m {secs}s"
        return f"{secs}s"
    except Exception:
        return f"{duration}s"


def _normalize_run_repos(
    patch_repos_raw: Any,
    scanned_repos_raw: Any,
    applied_repos_raw: Any,
) -> list[dict[str, Any]]:
    """
    Produces a unified list of repository records with applied/scanned status,
    channel, version, and sha from patched.json and/or last_run_report.json.
    """
    repos_out: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()

    applied_set: set[str] = set()
    if isinstance(applied_repos_raw, (list, tuple, set)):
        applied_set = {str(r).strip() for r in applied_repos_raw if str(r).strip()}

    scanned_map: dict[str, str] = {}
    if isinstance(scanned_repos_raw, dict):
        for r_url, ch in scanned_repos_raw.items():
            u = str(r_url).strip()
            if u:
                scanned_map[u] = str(ch or "latest")
    elif isinstance(scanned_repos_raw, (list, tuple, set)):
        for r_url in scanned_repos_raw:
            u = str(r_url).strip()
            if u:
                scanned_map[u] = "latest"

    if isinstance(patch_repos_raw, dict) and patch_repos_raw:
        for repo_url, channels in patch_repos_raw.items():
            u = str(repo_url).strip()
            if not u:
                continue
            if isinstance(channels, dict) and channels:
                for ch_name, ch_info in channels.items():
                    ch = str(ch_name or "latest")
                    info = ch_info if isinstance(ch_info, dict) else {}
                    is_applied = bool(info.get("applied", True)) if "applied" in info else (not applied_set or u in applied_set)
                    repos_out.append({
                        "url": u,
                        "slug": _clean_repo_slug(u),
                        "owner": _extract_repo_owner(u),
                        "channel": ch,
                        "version": info.get("version"),
                        "sha": info.get("sha"),
                        "applied": is_applied,
                    })
                    seen_keys.add((u, ch))
            else:
                ch = scanned_map.get(u, "latest")
                repos_out.append({
                    "url": u,
                    "slug": _clean_repo_slug(u),
                    "owner": _extract_repo_owner(u),
                    "channel": ch,
                    "version": None,
                    "sha": None,
                    "applied": (u in applied_set) if applied_set else True,
                })
                seen_keys.add((u, ch))
    elif isinstance(patch_repos_raw, list) and patch_repos_raw:
        for item in patch_repos_raw:
            u = str(item).strip()
            if not u:
                continue
            ch = scanned_map.get(u, "latest")
            repos_out.append({
                "url": u,
                "slug": _clean_repo_slug(u),
                "owner": _extract_repo_owner(u),
                "channel": ch,
                "version": None,
                "sha": None,
                "applied": (u in applied_set) if applied_set else True,
            })
            seen_keys.add((u, ch))

    # Ensure any scanned repos missing from patch.repos are also included
    for u, ch in scanned_map.items():
        if any(existing_u == u for existing_u, _ in seen_keys):
            continue
        repos_out.append({
            "url": u,
            "slug": _clean_repo_slug(u),
            "owner": _extract_repo_owner(u),
            "channel": ch,
            "version": None,
            "sha": None,
            "applied": u in applied_set,
        })
        seen_keys.add((u, ch))

    # Ensure any applied repos missing from both are included
    for u in applied_set:
        if any(existing_u == u for existing_u, _ in seen_keys):
            continue
        repos_out.append({
            "url": u,
            "slug": _clean_repo_slug(u),
            "owner": _extract_repo_owner(u),
            "channel": "latest",
            "version": None,
            "sha": None,
            "applied": True,
        })

    return repos_out


def _normalize_run_attempts(
    raw_attempts: Any,
    fallback_repos: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Normalizes pipeline attempt entries from last_run_report.json."""
    attempts_out: list[dict[str, Any]] = []
    if not isinstance(raw_attempts, list):
        return attempts_out

    for idx, att in enumerate(raw_attempts):
        if not isinstance(att, dict):
            continue
        raw_ver = att.get("version") or att.get("target_version")
        if isinstance(raw_ver, (list, tuple)) and raw_ver:
            ver = str(raw_ver[0])
        else:
            ver = str(raw_ver or "Unknown")

        strat = att.get("strategy") or att.get("run") or 1
        try:
            strat_num = int(strat)
        except Exception:
            strat_num = 1
        strat_name = att.get("strategy_name") or (
            "Strategy 1 (All Repos)" if strat_num == 1 else "Strategy 2 (Version-Compatible)"
        )
        attempts_out.append({
            "attempt_number": idx + 1,
            "version": ver,
            "strategy": strat_num,
            "strategy_name": strat_name,
            "stage": str(att.get("stage") or "Morphe Patching"),
            "status": str(att.get("status") or "failed"),
            "reason": str(att.get("reason") or ""),
            "repos": [str(r).strip() for r in (att.get("repos") or fallback_repos or []) if str(r).strip()],
        })
    return attempts_out


def get_last_run_summary() -> dict[str, Any]:
    """
    Aggregates a structured summary of the latest pipeline run by combining:
      - state/logs/last_run.json (run metadata & exit status)
      - state/logs/last_run_report.json (packages patched/failed & attempt details)
      - state/patched.json (applied patches, repo versions/channels, aliases, APK metadata)
    """
    logs_dir = STATE_DIR / "logs"
    last_run_file = logs_dir / "last_run.json"
    last_report_file = logs_dir / "last_run_report.json"
    last_run_log_file = logs_dir / "last_run.log"
    build_report_file = STATE_DIR / "reports" / "build_report.html"

    last_run_data: dict[str, Any] | None = None
    last_run_ts = 0.0
    if last_run_file.is_file():
        try:
            parsed = json.loads(last_run_file.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                last_run_data = parsed
                last_run_ts = float(parsed.get("finished_at") or 0.0)
        except Exception as e:
            logger.debug(f"Could not read last_run.json: {e}")

    report_data: dict[str, Any] | None = None
    report_ts = 0.0
    if last_report_file.is_file():
        try:
            parsed = json.loads(last_report_file.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                report_data = parsed
                report_ts = float(parsed.get("timestamp") or 0.0)
        except Exception as e:
            logger.debug(f"Could not read last_run_report.json: {e}")

    has_html_report = build_report_file.is_file()
    cli_log_candidates = sorted(
        logs_dir.glob("automorph_*.log"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    ) if logs_dir.is_dir() else []
    has_debug_log = len(cli_log_candidates) > 0
    debug_log_file = cli_log_candidates[0].name if has_debug_log else None
    has_raw_log = last_run_log_file.is_file() or has_debug_log

    if last_run_data is None and report_data is None:
        return {
            "has_run": False,
            "report_available": False,
            "report_unavailable_reason": "No previous pipeline execution has been recorded yet.",
            "has_html_report": has_html_report,
            "has_raw_log": has_raw_log,
            "has_debug_log": has_debug_log,
            "debug_log_file": debug_log_file,
            "run_info": None,
            "counts": {"patched": 0, "failed": 0, "total_packages": 0, "total_attempts": 0},
            "patched_apps": [],
            "failed_apps": [],
        }

    # Determine whether last_run_report.json corresponds to the latest run
    report_available = False
    report_unavailable_reason: str | None = None

    if report_data is not None and (last_run_data is None or report_ts > last_run_ts + 5.0):
        # A CLI run happened more recently than last_run.json
        report_available = True
        failures_map = report_data.get("failures") or {}
        dur = report_data.get("duration")
        run_info: dict[str, Any] = {
            "run_id": f"cli-{int(report_ts)}",
            "status": "failed" if failures_map else "success",
            "returncode": 1 if failures_map else 0,
            "duration_seconds": dur,
            "duration_formatted": _format_duration_short(dur),
            "finished_at": report_ts,
            "source": "cli",
            "package": None,
        }
    elif last_run_data is not None and (report_data is None or last_run_ts > report_ts + 15.0):
        # Latest Web UI/scheduled run exited/stopped before dispatcher wrote last_run_report.json
        run_info = dict(last_run_data)
        if "duration_formatted" not in run_info:
            run_info["duration_formatted"] = _format_duration_short(run_info.get("duration_seconds"))
        rc = run_info.get("returncode")
        if rc == 130 or run_info.get("status") == "stopped":
            report_unavailable_reason = "This run was stopped before completing. Open the Raw Console Log to inspect its output."
        elif run_info.get("status") == "failed":
            report_unavailable_reason = "This run exited before generating a build report. Open the Raw Console Log to inspect what failed."
        else:
            report_unavailable_reason = "No structured build report was generated for this run. Open the Raw Console Log for details."
    else:
        # Both exist for the same run
        report_available = report_data is not None
        run_info = dict(last_run_data or {})
        if "duration_formatted" not in run_info:
            run_info["duration_formatted"] = _format_duration_short(
                run_info.get("duration_seconds") if run_info.get("duration_seconds") is not None else (report_data or {}).get("duration")
            )
        if not run_info.get("finished_at") and report_ts:
            run_info["finished_at"] = report_ts

    tz = get_current_timezone()
    finished_at = float(run_info.get("finished_at") or 0.0)
    if finished_at > 0:
        dt = datetime.fromtimestamp(finished_at, tz=tz)
        run_info["finished_at_formatted"] = dt.strftime("%b %d, %Y at %H:%M")
    else:
        run_info["finished_at_formatted"] = None

    if not report_available or report_data is None:
        outcome = "stopped" if (run_info.get("returncode") == 130 or run_info.get("status") == "stopped") else str(run_info.get("status") or "failed")
        run_info["outcome"] = outcome
        return {
            "has_run": True,
            "report_available": False,
            "report_unavailable_reason": report_unavailable_reason,
            "has_html_report": has_html_report,
            "has_raw_log": has_raw_log,
            "has_debug_log": has_debug_log,
            "debug_log_file": debug_log_file,
            "run_info": run_info,
            "counts": {"patched": 0, "failed": 0, "total_packages": 0, "total_attempts": 0},
            "patched_apps": [],
            "failed_apps": [],
        }

    patched_registry = load_patched_registry()
    success_map = report_data.get("success") or {}
    failures_map = report_data.get("failures") or {}

    patched_apps: list[dict[str, Any]] = []
    failed_apps: list[dict[str, Any]] = []
    total_attempts = 0

    for pkg_name, raw_s in success_map.items():
        s_data = raw_s if isinstance(raw_s, dict) else {"dest": raw_s}
        dest_str = str(s_data.get("dest") or s_data.get("path") or "")
        dest_path = Path(dest_str) if dest_str else None
        version_str = dest_path.parent.name if (dest_path and dest_path.parent and dest_path.parent.name) else ""

        pkg_reg = patched_registry.get(pkg_name)
        reg_ver_info: dict[str, Any] = {}
        if isinstance(pkg_reg, dict) and pkg_reg:
            if version_str and version_str in pkg_reg and isinstance(pkg_reg[version_str], dict):
                reg_ver_info = pkg_reg[version_str]
            else:
                # Match by package.patched_version_name if version dir differs
                for ver_key, v_info in pkg_reg.items():
                    if not isinstance(v_info, dict):
                        continue
                    p_meta = v_info.get("package", {}) if isinstance(v_info.get("package"), dict) else {}
                    if version_str and p_meta.get("patched_version_name") == version_str:
                        reg_ver_info = v_info
                        break
                if not reg_ver_info:
                    last_key = list(pkg_reg.keys())[-1]
                    if isinstance(pkg_reg[last_key], dict):
                        reg_ver_info = pkg_reg[last_key]
                        if not version_str:
                            version_str = last_key

        meta_dict = reg_ver_info.get("metadata", {}) if isinstance(reg_ver_info.get("metadata"), dict) else {}
        pkg_dict = reg_ver_info.get("package", {}) if isinstance(reg_ver_info.get("package"), dict) else {}
        file_dict = reg_ver_info.get("file", {}) if isinstance(reg_ver_info.get("file"), dict) else {}
        patch_dict = reg_ver_info.get("patch", {}) if isinstance(reg_ver_info.get("patch"), dict) else {}

        if not version_str:
            version_str = str(pkg_dict.get("patched_version_name") or "Unknown")

        arch = str(pkg_dict.get("arch") or s_data.get("arch") or "arm64-v8a")
        clean_name = str(pkg_dict.get("clean_name") or "") or None
        icon_url = str(meta_dict.get("icon_url") or "") or None

        repos = _normalize_run_repos(
            patch_dict.get("repos") or reg_ver_info.get("repos"),
            s_data.get("scanned_repos"),
            s_data.get("applied_repos"),
        )
        applied_repo_urls = [r["url"] for r in repos if r.get("applied")]

        # Applied patches from patched.json (with result.json fallback)
        applied_patches: list[dict[str, Any]] = []
        raw_applied_patches = patch_dict.get("applied_patches") or reg_ver_info.get("applied_patches") or {}
        if isinstance(raw_applied_patches, dict) and raw_applied_patches:
            for p_name, p_val in raw_applied_patches.items():
                if isinstance(p_val, dict):
                    r_url = str(p_val.get("repo") or "").strip()
                    owner = str(p_val.get("owner") or "").strip() or _extract_repo_owner(r_url)
                    raw_alias = str(p_val.get("alias") or "").strip()
                    alias = None if raw_alias in ("", "Unable to detemine alias", "Unable to determine alias") else raw_alias
                    raw_opts = p_val.get("options")
                    opts = None if raw_opts == "Unable to determine patch options" else raw_opts
                else:
                    r_url = str(p_val or "").strip()
                    owner = _extract_repo_owner(r_url)
                    alias = None
                    opts = None
                applied_patches.append({
                    "name": str(p_name).strip(),
                    "alias": alias,
                    "repo": r_url,
                    "repo_slug": _clean_repo_slug(r_url),
                    "owner": owner,
                    "options": opts,
                })
        elif isinstance(raw_applied_patches, list):
            for item in raw_applied_patches:
                if isinstance(item, dict):
                    r_url = str(item.get("repo") or "").strip()
                    applied_patches.append({
                        "name": str(item.get("name") or "Patch").strip(),
                        "alias": item.get("alias"),
                        "repo": r_url,
                        "repo_slug": _clean_repo_slug(r_url),
                        "owner": str(item.get("owner") or "").strip() or _extract_repo_owner(r_url),
                        "options": item.get("options"),
                    })
                elif isinstance(item, str):
                    applied_patches.append({
                        "name": item.strip(),
                        "alias": None,
                        "repo": "",
                        "repo_slug": "",
                        "owner": "",
                        "options": None,
                    })

        # Fallback to result.json on disk if patched.json lacked applied_patches
        apk_candidate = None
        if dest_path and dest_path.is_file():
            apk_candidate = dest_path
        elif version_str and version_str != "Unknown":
            ver_dir = PATCHED_DIR / pkg_name / version_str
            if ver_dir.is_dir():
                apks = list(ver_dir.glob("*.apk"))
                if apks:
                    apk_candidate = apks[0]

        result_file = (apk_candidate.parent / "result.json") if apk_candidate else (PATCHED_DIR / pkg_name / version_str / "result.json")
        has_result_json = result_file.is_file()
        if not applied_patches and has_result_json:
            try:
                res_json = json.loads(result_file.read_text(encoding="utf-8"))
                for p_item in (res_json.get("appliedPatches") or []):
                    p_name = p_item.get("name") if isinstance(p_item, dict) else str(p_item)
                    p_opts = p_item.get("options") if isinstance(p_item, dict) else None
                    applied_patches.append({
                        "name": str(p_name).strip(),
                        "alias": None,
                        "repo": "",
                        "repo_slug": "",
                        "owner": "",
                        "options": p_opts,
                    })
            except Exception:
                pass

        raw_strat = patch_dict.get("strat") or reg_ver_info.get("strat") or s_data.get("strategy") or 1
        try:
            strat_num = int(raw_strat)
        except Exception:
            strat_num = 1
        strat_name = "Strategy 1 (All Repos)" if strat_num == 1 else "Strategy 2 (Version-Compatible)"

        raw_att = patch_dict.get("attempt") or reg_ver_info.get("attempt") or s_data.get("attempt") or 1
        try:
            winning_attempt_num = int(raw_att)
        except Exception:
            winning_attempt_num = 1

        prior_attempts = _normalize_run_attempts(s_data.get("attempts"), applied_repo_urls)
        all_attempts = list(prior_attempts) + [{
            "attempt_number": len(prior_attempts) + 1,
            "version": version_str,
            "strategy": strat_num,
            "strategy_name": strat_name,
            "stage": "Morphe Patching",
            "status": "success",
            "reason": "",
            "repos": applied_repo_urls,
            "applied_count": len(applied_patches),
        }]
        total_attempts += len(all_attempts)

        download_url = None
        result_json_url = None
        if apk_candidate and apk_candidate.is_file():
            try:
                rel_apk = apk_candidate.resolve().relative_to(PATCHED_DIR.resolve())
                download_url = f"/repo/files/{rel_apk.as_posix()}"
            except Exception:
                pass
        if has_result_json:
            try:
                rel_res = result_file.resolve().relative_to(PATCHED_DIR.resolve())
                result_json_url = f"/repo/files/{rel_res.as_posix()}"
            except Exception:
                pass

        patched_apps.append({
            "package": pkg_name,
            "clean_name": clean_name,
            "icon_url": icon_url,
            "version": version_str,
            "arch": arch,
            "strategy": strat_num,
            "strategy_name": strat_name,
            "attempt": winning_attempt_num,
            "total_attempts": len(all_attempts),
            "morphe_desktop_version": patch_dict.get("morphe_desktop_version"),
            "built_at": meta_dict.get("time"),
            "file_name": file_dict.get("file_name") or (apk_candidate.name if apk_candidate else None),
            "file_size": file_dict.get("file_size"),
            "sha256": file_dict.get("sha256"),
            "download_url": download_url,
            "result_json_url": result_json_url,
            "repos": repos,
            "applied_patches": applied_patches,
            "attempts": all_attempts,
        })

    for pkg_name, raw_f in failures_map.items():
        f_data = raw_f if isinstance(raw_f, dict) else {"reason": str(raw_f)}
        raw_targets = f_data.get("target_versions") or []
        target_versions = [
            str(t[0]) if isinstance(t, (list, tuple)) and t else str(t)
            for t in (list(raw_targets) if isinstance(raw_targets, (list, tuple, set)) else [raw_targets])
            if t is not None
        ]

        repos = _normalize_run_repos(
            None,
            f_data.get("scanned_repos"),
            f_data.get("applied_repos"),
        )
        attempts = _normalize_run_attempts(
            f_data.get("attempts"),
            [r["url"] for r in repos],
        )
        if not attempts and f_data.get("reason"):
            attempts.append({
                "attempt_number": 1,
                "version": target_versions[0] if target_versions else "Unknown",
                "strategy": 1,
                "strategy_name": "Strategy 1 (All Repos)",
                "stage": str(f_data.get("stage") or "Pipeline"),
                "status": "failed",
                "reason": str(f_data.get("reason")),
                "repos": [r["url"] for r in repos],
            })
        total_attempts += max(len(attempts), 1)

        # Pull icon/clean_name from any previously indexed version in patched.json if present
        clean_name = None
        icon_url = None
        pkg_reg = patched_registry.get(pkg_name)
        if isinstance(pkg_reg, dict) and pkg_reg:
            last_entry = pkg_reg[list(pkg_reg.keys())[-1]]
            if isinstance(last_entry, dict):
                clean_name = (last_entry.get("package") or {}).get("clean_name") or None
                icon_url = (last_entry.get("metadata") or {}).get("icon_url") or None

        failed_apps.append({
            "package": pkg_name,
            "clean_name": clean_name,
            "icon_url": icon_url,
            "arch": str(f_data.get("arch") or "arm64-v8a"),
            "target_versions": target_versions,
            "repos": repos,
            "attempts": attempts,
        })

    if patched_apps and failed_apps:
        outcome = "partial"
    elif failed_apps:
        outcome = "failed"
    elif patched_apps:
        outcome = "success"
    else:
        outcome = "up_to_date"

    run_info["outcome"] = outcome

    return {
        "has_run": True,
        "report_available": True,
        "report_unavailable_reason": None,
        "has_html_report": has_html_report,
        "has_raw_log": has_raw_log,
        "has_debug_log": has_debug_log,
        "debug_log_file": debug_log_file,
        "run_info": run_info,
        "counts": {
            "patched": len(patched_apps),
            "failed": len(failed_apps),
            "total_packages": len(patched_apps) + len(failed_apps),
            "total_attempts": total_attempts,
        },
        "patched_apps": patched_apps,
        "failed_apps": failed_apps,
    }


# Initialize active timezone on module import
try:
    apply_timezone()
except Exception:
    pass

