"""
AutoMorph FastAPI Application.
Provides REST and SSE endpoints for dashboard metrics, configuration management,
and real-time patching execution.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sys
import time
from typing import Any
import urllib.parse
import uuid
from zipfile import BadZipFile, ZipFile

from fastapi import Body, FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse

from pyaxmlparser import APK

from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES, GZipMiddleware
from pydantic import BaseModel

from . import config_manager, morphe_updater, mutex, options_manager, repo_version_checker, update_checker
from .runner import runner


logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("automorph.api")

app = FastAPI(title="AutoMorph Management API", version="2.1.0")
delivery_app = FastAPI(
    title="AutoMorph Delivery",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

# Enable gzip compression for responses >= 1000 bytes (e.g. 3.6MB catalog -> ~250KB),
# but exclude Android APKs and binary streams so they stream uncompressed with Content-Length intact.
EXCLUDED_COMPRESSION_TYPES = DEFAULT_EXCLUDED_CONTENT_TYPES + (
    "application/vnd.android.package-archive",
    "application/octet-stream",
)
app.add_middleware(
    GZipMiddleware,
    minimum_size=1000,
    exclude_content_types=EXCLUDED_COMPRESSION_TYPES,
)

# Allow CORS for development or external ingress
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class NoCacheHeadersMiddleware:
    """Pure ASGI middleware to attach no-cache headers without BaseHTTPMiddleware disconnect errors."""

    def __init__(self, asgi_app: Any) -> None:
        self.app = asgi_app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "").lower()
        needs_no_cache = (
            path.startswith("/api/")
            or path.endswith((".js", ".css", ".html"))
            or path in ("/", "")
        )
        if not needs_no_cache:
            await self.app(scope, receive, send)
            return

        async def send_with_no_cache(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                from starlette.datastructures import MutableHeaders
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
                headers["Pragma"] = "no-cache"
                headers["Expires"] = "0"
            await send(message)

        await self.app(scope, receive, send_with_no_cache)


app.add_middleware(NoCacheHeadersMiddleware)

from dotenv import load_dotenv

PROJECT_ROOT = Path(os.getenv("AUTOMORPH_ROOT", Path(__file__).resolve().parent.parent.parent))
if (PROJECT_ROOT / ".env").is_file():
    load_dotenv(PROJECT_ROOT / ".env")

scripts_dir = str(PROJECT_ROOT / "scripts")
if scripts_dir not in sys.path:
    sys.path.insert(0, scripts_dir)
try:
    import proxy_utils
    proxy_utils.setup_proxy()
except Exception as e:
    logging.warning(f"Could not initialize proxy on startup: {e}")


# ---------------------------------------------------------------------------
# Helper Models & Calculations
# ---------------------------------------------------------------------------

class AppConfigRequest(BaseModel):
    package: str
    package_name: str | None = None
    repos: list[str | dict[str, Any]] = []
    repo_channels: dict[str, str] = {}
    patch_aliases: list[dict[str, Any]] = []
    override_arch: str | None = None
    architecture: str | None = None


class AppToggleRequest(BaseModel):
    package: str
    enabled: bool


class RunRequest(BaseModel):
    package: str | None = None
    source: str = "manual"
    target_version: str | None = None
    local_only: bool | None = None


class RepoRequest(BaseModel):
    repo_url: str


class RepoDownloadRequest(BaseModel):
    repo_url: str
    channel: str = "latest"


class OptionsSaveRequest(BaseModel):
    patches: dict[str, Any]
    meta: dict[str, Any] | None = None


class DownloadOptionsRequest(BaseModel):
    repos: list[str | dict[str, Any]] | None = None
    repo_channels: dict[str, str] = {}
    force: bool = False


class SystemSettingsRequest(BaseModel):
    architecture: str | None = None
    striplibs: bool | None = None
    low_spec_mode: bool | None = None
    schedule_time: str | None = None
    run_on_startup: bool | None = None
    timezone: str | None = None
    max_logs: int | None = None
    max_original_packages: int | None = None
    max_patched_packages: int | None = None
    preferred_endpoint: str | None = None
    custom_base_url: str | None = None
    base_url: str | None = None


class TunnelsSettingsRequest(BaseModel):
    tailscale: dict[str, Any] | None = None


class EmailSettingsRequest(BaseModel):
    enabled: bool | None = None
    smtp_server: str | None = None
    smtp_port: int | None = None
    use_tls: bool | None = None
    use_ssl: bool | None = None
    sender_name: str | None = None
    sender_email: str | None = None
    recipients: list[str] | str | None = None
    subject_prefix: str | None = None
    attach_result_json: bool | None = None
    layout_mode: str | None = None
    compact_threshold: int | None = None


class TestEmailRequest(BaseModel):
    email_config: dict[str, Any] | None = None
    recipient: str | None = None


class DeleteAppRequest(BaseModel):
    delete_config: bool = True
    delete_patched: bool = False
    delete_original: bool = False
    delete_options: bool = False


def format_bytes(bytes_count: int) -> str:
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if bytes_count < 1024.0:
            return f"{bytes_count:.2f} {unit}"
        bytes_count /= 1024.0
    return f"{bytes_count:.2f} PB"


# Module-level tracking for scheduler execution target: (target_date, schedule_time_str)
last_executed_target: tuple[date, str] | None = None


def rearm_scheduler() -> None:
    """Resets the scheduled run marker so a new or updated schedule can trigger today."""
    global last_executed_target
    last_executed_target = None


def resolve_schedule_target() -> tuple[str, int, int, Any, datetime]:
    """Resolves configured schedule time, target hour/minute, timezone, and current datetime."""
    tz_obj = None
    try:
        sys_settings = config_manager.get_all_settings().get("system", {})
        schedule_str = str(sys_settings.get("schedule_time") or os.getenv("SCHEDULE_TIME", "03:00")).strip()
        tz_str = str(sys_settings.get("timezone") or os.getenv("TZ", "Etc/UTC")).strip()
        try:
            from zoneinfo import ZoneInfo
            tz_obj = ZoneInfo(tz_str)
        except Exception:
            tz_obj = None
    except Exception:
        schedule_str = os.getenv("SCHEDULE_TIME", "03:00").strip()

    try:
        parts = schedule_str.split(":")
        target_hour = int(parts[0])
        target_minute = int(parts[1]) if len(parts) > 1 else 0
    except Exception:
        target_hour, target_minute = 3, 0

    if target_hour >= 24:
        target_hour, target_minute = divmod(target_hour, 60)

    now = datetime.now(tz=tz_obj) if tz_obj else datetime.now()
    return schedule_str, target_hour, target_minute, tz_obj, now


def get_next_run_info() -> dict[str, Any]:
    global last_executed_target
    schedule_str, target_hour, target_minute, _, now = resolve_schedule_target()

    formatted_target_str = f"{target_hour:02d}:{target_minute:02d}"
    target_today = now.replace(hour=target_hour, minute=target_minute, second=0, microsecond=0)

    current_target = (now.date(), formatted_target_str)
    if last_executed_target == current_target or now >= target_today:
        next_dt = target_today + timedelta(days=1)
    else:
        next_dt = target_today

    delta = next_dt - now
    total_sec = max(0, int(delta.total_seconds()))
    hours = int(total_sec // 3600)
    minutes = int((total_sec % 3600) // 60)

    return {
        "schedule_time": schedule_str,
        "next_run_iso": next_dt.isoformat(),
        "seconds_until": total_sec,
        "countdown_formatted": f"in {hours}h {minutes}m" if hours > 0 else f"in {minutes}m",
        "display_time": next_dt.strftime("%b %d, %H:%M"),
    }


_last_storage_stats: dict[str, Any] = {}
_last_storage_stats_time: float = 0.0


def get_storage_stats() -> dict[str, Any]:
    global _last_storage_stats, _last_storage_stats_time
    now = time.time()
    if _last_storage_stats and (now - _last_storage_stats_time < 15.0):
        return _last_storage_stats

    patched_dir = PROJECT_ROOT / "apps" / "patched"
    if not patched_dir.is_dir():
        return {"apk_count": 0, "total_bytes": 0, "formatted_size": "0 B"}

    total_bytes = 0
    apk_count = 0
    seen_apks: set[Path] = set()

    # 1. Fast lookup from patched.json registry
    try:
        registry = config_manager.load_patched_registry()
        for pkg, versions in registry.items():
            if isinstance(versions, dict):
                for ver, info in versions.items():
                    if isinstance(info, dict):
                        file_info = info.get("file", {}) if isinstance(info.get("file"), dict) else {}
                        loc_str = str(file_info.get("location") or info.get("location") or "")
                        loc = Path(loc_str) if loc_str else None
                        if not loc or not loc.is_file():
                            candidate = patched_dir / pkg / ver / f"{pkg}_{ver}_patched.apk"
                            if candidate.is_file():
                                loc = candidate
                        if loc and loc.is_file():
                            sz = loc.stat().st_size
                            total_bytes += sz
                            apk_count += 1
                            seen_apks.add(loc.resolve())
    except Exception:
        pass

    # 2. Check for any legacy or unindexed APKs on disk (shallow 2-level scan)
    try:
        for pkg_entry in patched_dir.iterdir():
            if pkg_entry.is_dir():
                for ver_entry in pkg_entry.iterdir():
                    if ver_entry.is_dir():
                        for apk_file in ver_entry.glob("*.apk"):
                            r_apk = apk_file.resolve()
                            if r_apk not in seen_apks:
                                try:
                                    total_bytes += r_apk.stat().st_size
                                    apk_count += 1
                                    seen_apks.add(r_apk)
                                except Exception:
                                    pass
    except Exception:
        pass

    result = {
        "apk_count": apk_count,
        "total_bytes": total_bytes,
        "formatted_size": format_bytes(total_bytes),
    }
    _last_storage_stats = result
    _last_storage_stats_time = now
    return result


# ---------------------------------------------------------------------------
# Background Scheduler & Startup Runner
# ---------------------------------------------------------------------------

async def scheduler_background_loop() -> None:
    global last_executed_target
    logger.info("[*] Pipeline scheduler initialized in background.")

    while True:
        try:
            _, sched_hour, sched_minute, _, now = resolve_schedule_target()
            formatted_sched_str = f"{sched_hour:02d}:{sched_minute:02d}"
            current_target = (now.date(), formatted_sched_str)

            if (
                now.hour == sched_hour
                and now.minute == sched_minute
                and last_executed_target != current_target
            ):
                logger.info(f"[*] Scheduled time reached ({sched_hour:02d}:{sched_minute:02d}). Launching automated pipeline...")
                try:
                    await runner.trigger_run(source="scheduler")
                    last_executed_target = current_target
                except Exception as e:
                    logger.warning(f"[!] Scheduled run trigger skipped or deferred: {e}")

            await asyncio.sleep(25)
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.warning(f"Error in scheduler background loop: {e}")
            await asyncio.sleep(25)


@app.on_event("startup")
async def startup_event() -> None:
    logger.info("Initializing AutoMorph backend...")

    # Ensure required apps and data directories exist
    apps_dir = PROJECT_ROOT / "apps"
    for d in [
        apps_dir,
        apps_dir / "original",
        apps_dir / "patched",
        PROJECT_ROOT / "tools" / "automorph-data",
        PROJECT_ROOT / "tools" / "automorph-data" / "options",
        PROJECT_ROOT / "tools" / "automorph-data" / "state",
        PROJECT_ROOT / "tools" / "automorph-data" / "state" / "logs",
        PROJECT_ROOT / "tools" / "automorph-data" / "state" / "reports",
        PROJECT_ROOT / "tools" / "morphe-data",
    ]:
        d.mkdir(parents=True, exist_ok=True)

    # Ensure default config.yaml and app_sources.yaml exist
    config_manager.ensure_config_exists()

    # Check and migrate legacy patched.json and config.yaml schemas if present (pre-v1.0 migration)
    try:
        scripts_dir = str(PROJECT_ROOT / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import migrate_patched_json
        patched_json_file = PROJECT_ROOT / "tools" / "automorph-data" / "state" / "patched.json"
        if patched_json_file.is_file():
            migrate_patched_json.migrate_patched_json(patched_json_file)
    except Exception as e:
        logger.warning(f"Could not check/migrate patched.json on startup: {e}")

    try:
        import migrate_config_yaml
        config_yaml_file = PROJECT_ROOT / "tools" / "automorph-data" / "config.yaml"
        options_dir = PROJECT_ROOT / "tools" / "automorph-data" / "options"
        if config_yaml_file.is_file():
            migrate_config_yaml.migrate_all(config_yaml_file, options_dir)
    except Exception as e:
        logger.warning(f"Could not check/migrate config.yaml on startup: {e}")

    # Apply configured system timezone
    config_manager.apply_timezone()

    # Ensure Morphe CLI is downloaded on first-time startup if not present
    try:
        import morphe_cli
        if not morphe_cli.is_cli_installed(PROJECT_ROOT):
            logger.info("[*] Morphe CLI not detected on startup. Downloading latest CLI before server ready...")
            try:
                await asyncio.wait_for(asyncio.to_thread(morphe_cli.update_morphe_cli, PROJECT_ROOT), timeout=35.0)
            except asyncio.TimeoutError:
                logger.warning("[!] Morphe CLI startup download exceeded 35s timeout. Continuing startup in background...")
    except Exception as e:
        logger.warning(f"Could not check/download Morphe CLI on startup: {e}")

    # Start background scheduler
    asyncio.create_task(scheduler_background_loop())

    # Check RUN_ON_STARTUP from config
    settings = config_manager.get_all_settings().get("system", {})
    run_on_startup = settings.get("run_on_startup", False)
    if run_on_startup:
        async def initial_startup_run() -> None:
            await asyncio.sleep(3)  # Brief delay to allow uvicorn to fully bind port 8000
            logger.info("[*] RUN_ON_STARTUP is enabled. Launching initial pipeline execution...")
            try:
                await runner.trigger_run(source="startup")
            except Exception as e:
                logger.warning(f"[!] Initial startup run skipped: {e}")

        asyncio.create_task(initial_startup_run())


def get_app_version() -> dict[str, Any]:
    """Resolves build/version code (e.g. 0.01) from web/version.json or env."""
    version_file = PROJECT_ROOT / "web" / "version.json"
    if version_file.is_file():
        try:
            with version_file.open("r", encoding="utf-8") as f:
                data = json.load(f)
                ver = data.get("version") or data.get("commit") or "0.01"
                branch = data.get("branch")
                commit = data.get("commit")
                run_number = data.get("run_number")
                return {
                    "version": str(ver),
                    "branch": str(branch) if branch else None,
                    "run_number": run_number,
                    "commit": str(commit)[:7] if commit else None,
                }
        except Exception:
            pass
    return {"version": os.getenv("APP_VERSION", "0.01"), "branch": None, "run_number": None, "commit": None}


@app.get("/api/version")
async def get_version() -> dict[str, Any]:
    return get_app_version()


@app.get("/api/updates/check")
async def check_updates(force: bool = False) -> dict[str, Any]:
    """
    Checks GitHub Actions for published image updates on the container's active branch.
    Includes ETag support and 60-second cooldown on force=True.
    """
    return await asyncio.to_thread(update_checker.check_for_updates, force=force)


@app.get("/api/morphe/check")
async def check_morphe_updates(force: bool = False) -> dict[str, Any]:
    """
    Checks GitHub Releases for MorpheApp/morphe-desktop (stable releases only).
    Includes ETag support and 60-second cooldown on force=True.
    """
    return await asyncio.to_thread(morphe_updater.check_morphe_updates, force=force)


@app.post("/api/morphe/update")
async def update_morphe_desktop() -> dict[str, Any]:
    """
    Downloads, verifies, and atomically installs the latest stable Morphe Desktop JAR,
    removing previous morphe-desktop-*.jar files in tools/.
    """
    if runner.is_running or mutex.get_active_lock() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot update Morphe Desktop while a pipeline run is active.",
        )
    try:
        return await asyncio.to_thread(morphe_updater.install_morphe_update)
    except RuntimeError as e:
        msg = str(e)
        if "already in progress" in msg.lower() or "pipeline run is active" in msg.lower():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=msg) from e
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=msg) from e
    except Exception as e:
        logger.exception("Failed to update Morphe Desktop")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e)) from e


@app.get("/api/status")
def get_status() -> dict[str, Any]:
    active_lock = mutex.get_active_lock()
    last_run = runner.get_last_run_info()

    # Read configured apps and distinct repos count
    try:
        cfg = config_manager.get_full_config()
        packages = cfg.get("packages", []) or cfg.get("apps", [])
        configured_apps_count = len(packages)
        all_repos = set()
        for p in packages:
            if isinstance(p, dict):
                for r in p.get("repos", []):
                    url = r.get("url") if isinstance(r, dict) else None
                    if url and isinstance(url, str):
                        all_repos.add(url.strip())
        repos_count = len(all_repos)
    except Exception:
        configured_apps_count = 0
        repos_count = 0
    active_run = None
    if runner.is_running:
        active_run = {
            "run_id": runner.active_run_id,
            "source": runner.active_source,
            "package": runner.active_package,
            "started_at": runner.start_time,
        }
    elif active_lock:
        active_run = {
            "run_id": active_lock.get("run_id"),
            "source": active_lock.get("source"),
            "package": active_lock.get("package"),
            "started_at": active_lock.get("started_at"),
        }

    return {
        "is_running": active_lock is not None or runner.is_running,
        "active_lock": active_lock,
        "active_run": active_run,
        "next_run": get_next_run_info(),
        "last_run": last_run,
        "storage": get_storage_stats(),
        "stats": {
            "configured_apps": configured_apps_count,
            "connected_repos": repos_count,
        },
        "version": get_app_version(),
        "morphe_version": morphe_updater.get_local_morphe_version(),
    }


@app.get("/api/catalog")
def get_catalog(refresh: bool = False) -> Response:
    """
    Serves the Morphe bundles catalog (store, bundles, compatibilities) enriched
    with official Morphe default applications and the MorpheApp/morphe-patches bundle.
    """
    try:
        import sys
        scripts_dir = str(PROJECT_ROOT / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import apkpure_fetcher

        data = apkpure_fetcher.get_morphe_catalog(force_refresh=refresh)
        return JSONResponse(data, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
    except Exception as e:
        logger.error(f"Error fetching catalog: {e}", exc_info=True)
        try:
            import apkpure_fetcher
            catalog_file = PROJECT_ROOT / "tools" / "automorph-data" / "state" / "morphe_catalog.json"
            if catalog_file.is_file():
                with open(catalog_file, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                    return JSONResponse(apkpure_fetcher.enrich_morphe_catalog(raw), headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
        except Exception:
            pass
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/config")
def get_config() -> dict[str, Any]:
    try:
        return config_manager.get_full_config()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/settings")
def get_settings() -> dict[str, Any]:
    try:
        return config_manager.get_all_settings()
    except Exception as e:
        logger.error(f"Error fetching settings: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/settings/cli/update")
async def update_morphe_cli_endpoint(force: bool = False) -> dict[str, Any]:
    """
    Checks GitHub for Morphe CLI updates, downloads the latest release if available,
    and updates tools/morphe.jar.
    """
    try:
        import morphe_cli
        res = await asyncio.to_thread(morphe_cli.update_morphe_cli, PROJECT_ROOT, force=force)
        res["installed_version"] = morphe_cli.get_installed_cli_version(PROJECT_ROOT)
        return res
    except Exception as e:
        logger.error(f"Error checking/updating Morphe CLI: {e}", exc_info=True)
        import morphe_cli
        return {
            "status": "error",
            "error": str(e),
            "installed_version": morphe_cli.get_installed_cli_version(PROJECT_ROOT),
        }


@app.get("/api/settings/cli/version")
async def get_morphe_cli_version_endpoint() -> dict[str, Any]:
    """
    Returns currently installed Morphe CLI version and jar path.
    """
    import morphe_cli
    ver = morphe_cli.get_installed_cli_version(PROJECT_ROOT)
    return {
        "installed_version": ver,
        "is_installed": morphe_cli.is_cli_installed(PROJECT_ROOT),
        "jar_path": str(morphe_cli.get_morphe_jar_path(PROJECT_ROOT) or ""),
    }


@app.post("/api/settings/system")
async def update_system_settings(req: SystemSettingsRequest) -> dict[str, Any]:
    try:
        updated = config_manager.update_system_settings(req.dict(exclude_unset=True))
        rearm_scheduler()
        return {"status": "success", "settings": updated}
    except Exception as e:
        logger.error(f"Error updating system settings: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/settings/tunnels")
async def update_tunnels_settings(req: TunnelsSettingsRequest) -> dict[str, Any]:
    try:
        updated = config_manager.update_tunnels_settings(req.dict(exclude_unset=True))
        return {"status": "success", "tunnels": updated}
    except Exception as e:
        logger.error(f"Error updating tunnels settings: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e))



@app.post("/api/settings/email")
async def update_email_settings(req: EmailSettingsRequest) -> dict[str, Any]:
    try:
        updated = config_manager.update_email_settings(req.dict(exclude_unset=True))
        return {"status": "success", "email": updated}
    except Exception as e:
        logger.error(f"Error updating email settings: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/settings/email/test")
async def test_email(req: TestEmailRequest | None = None) -> dict[str, Any]:
    try:
        cfg = req.email_config if req else None
        rcpt = req.recipient if req else None
        res = config_manager.send_test_email(override=cfg, recipient=rcpt)
        if not res.get("success"):
            return JSONResponse(status_code=400, content=res)
        return res
    except Exception as e:
        logger.error(f"Error sending test email: {e}", exc_info=True)
        return JSONResponse(status_code=400, content={"success": False, "error": str(e)})


@app.post("/api/config/app")
async def add_or_update_app(req: AppConfigRequest) -> dict[str, Any]:
    try:
        result = config_manager.add_or_update_app(req.dict())
        return {"status": "success", "result": result}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/config/app/toggle")
async def toggle_app(req: AppToggleRequest) -> dict[str, Any]:
    try:
        success = config_manager.toggle_app_enabled(req.package, req.enabled)
        if not success:
            raise HTTPException(status_code=404, detail=f"Package '{req.package}' not found in configuration.")
        return {"status": "success", "package": req.package, "enabled": req.enabled}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def _rebuild_feeds_and_invalidate_cache(base_url: str) -> bool:
    """Rebuilds index-v2.json and obtainium-export.json from patched.json and clears storage cache."""
    global _last_storage_stats, _last_storage_stats_time
    _last_storage_stats = {}
    _last_storage_stats_time = 0.0

    state_dir = config_manager.STATE_DIR
    patched_json = config_manager.PATCHED_JSON_PATH
    if not patched_json.is_file():
        return False

    try:
        scripts_dir = PROJECT_ROOT / "scripts"
        if not scripts_dir.is_dir():
            scripts_dir = Path(__file__).resolve().parent.parent.parent / "scripts"
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
        import manager
        manager.build_all_jsons(state_dir, patched_json, base_url)
        return True
    except Exception as e:
        logger.error(f"Error rebuilding Obtainium/FDroid JSONs: {e}")
        return False


@app.get("/api/config/app/{package}/artifacts")
async def get_app_artifacts(package: str) -> dict[str, Any]:
    """Returns disk usage and counts for a package's original, patched, and options artifacts."""
    pkg = _validate_package_name(package)
    stats = config_manager.get_package_artifact_stats(pkg)
    for key in ("original", "patched", "options"):
        section = stats[key]
        section["formatted_size"] = format_bytes(section["total_bytes"])
    return {
        "package": pkg,
        "pipeline_running": runner.is_running or mutex.get_active_lock() is not None,
        **stats,
    }


@app.delete("/api/config/app/{package}")
async def delete_app(
    package: str,
    request: Request,
    req: DeleteAppRequest | None = Body(default=None),
) -> dict[str, Any]:
    pkg = _validate_package_name(package)
    if runner.is_running or mutex.get_active_lock() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot remove an app while a patching pipeline run is active.",
        )

    opts = req or DeleteAppRequest()
    if not (opts.delete_config or opts.delete_patched or opts.delete_original or opts.delete_options):
        raise HTTPException(status_code=400, detail="No deletion targets selected.")

    config_removed = False
    if opts.delete_config:
        config_removed = config_manager.delete_app(pkg)
        if not config_removed:
            raise HTTPException(status_code=404, detail="App package not found in config.")

    run_state_res = {"package_run_removed": False, "last_report_updated": False}
    if opts.delete_config or opts.delete_patched:
        run_state_res = config_manager.cleanup_package_run_state(pkg)

    freed_bytes = 0
    removed: dict[str, bool] = {
        "config": config_removed,
        "run_state": run_state_res["package_run_removed"] or run_state_res["last_report_updated"],
        "patched_files": False,
        "patched_registry": False,
        "feeds_rebuilt": False,
        "original_files": False,
        "options_files": False,
    }

    if opts.delete_patched:
        patched_existed, patched_freed = config_manager.delete_package_dir(
            config_manager.resolve_patched_root(), pkg
        )
        freed_bytes += patched_freed
        removed["patched_files"] = patched_existed
        removed["patched_registry"] = config_manager.remove_package_from_patched_json(pkg)
        removed["feeds_rebuilt"] = _rebuild_feeds_and_invalidate_cache(_get_base_url(request))

    if opts.delete_original:
        orig_existed, orig_freed = config_manager.delete_package_dir(
            config_manager.resolve_original_root(), pkg
        )
        freed_bytes += orig_freed
        removed["original_files"] = orig_existed

    if opts.delete_options:
        opt_res = config_manager.cleanup_package_options(pkg)
        freed_bytes += opt_res["freed_bytes"]
        removed["options_files"] = opt_res["dir_removed"] or opt_res["checksums_updated"]

    return {
        "status": "success",
        "package": pkg,
        "removed": removed,
        "freed_bytes": freed_bytes,
        "formatted_freed": format_bytes(freed_bytes),
    }


@app.get("/api/config/repos")
async def get_repos() -> list[str]:
    return config_manager.get_patch_repos()


@app.get("/api/repos/versions")
async def get_repo_versions(force: bool = False) -> dict[str, Any]:
    """
    Returns on-disk cached versions and upstream GitHub/GitLab versions
    (stable and pre-release) for all configured patch repositories.
    """
    return await asyncio.to_thread(repo_version_checker.check_repo_versions, force=force)


def _ensure_no_active_pipeline_for_repo_update() -> None:
    if runner.is_running or mutex.get_active_lock() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot update patch repositories while a patching pipeline run is active.",
        )


@app.post("/api/repos/download")
async def download_repo_update(req: RepoDownloadRequest) -> dict[str, Any]:
    """
    Downloads the latest release bundle (.mpp/.jar) for a specific repo and channel.
    """
    _ensure_no_active_pipeline_for_repo_update()
    try:
        download_res = await asyncio.to_thread(
            repo_version_checker.download_repo_bundle,
            req.repo_url,
            req.channel,
        )
        versions = await asyncio.to_thread(repo_version_checker.check_repo_versions, force=False)
        return {
            "status": "success",
            **download_res,
            "versions": versions,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error downloading repo update for {req.repo_url} ({req.channel}): {e}", exc_info=True)
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/repos/download-all")
async def download_all_repo_updates() -> dict[str, Any]:
    """
    Downloads all pending cached repository updates detected by repo_version_checker.
    """
    _ensure_no_active_pipeline_for_repo_update()
    try:
        return await asyncio.to_thread(repo_version_checker.download_all_repo_updates)
    except Exception as e:
        logger.error(f"Error downloading all repo updates: {e}", exc_info=True)
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/config/repos")
async def add_repo(req: RepoRequest) -> dict[str, Any]:
    added = config_manager.add_patch_repo(req.repo_url)
    if not added:
        raise HTTPException(status_code=400, detail="Repo already exists or URL invalid.")
    return {"status": "success", "repo_url": req.repo_url}


@app.delete("/api/config/repos")
async def delete_repo(req: RepoRequest) -> dict[str, Any]:
    removed = config_manager.delete_patch_repo(req.repo_url)
    if not removed:
        raise HTTPException(status_code=404, detail="Repo URL not found.")
    return {"status": "success", "repo_url": req.repo_url}


# ---------------------------------------------------------------------------
# Morphe Patch Options Management (/api/options)
# ---------------------------------------------------------------------------

@app.get("/api/options/{package}")
def get_app_options(package: str) -> dict[str, Any]:
    try:
        return options_manager.get_app_options(package)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/options/{package}/{owner}")
def get_owner_options(package: str, owner: str, channel: str | None = None) -> dict[str, Any]:
    try:
        opt = options_manager.get_owner_options(package, owner, channel=channel)
        if opt is None:
            raise HTTPException(status_code=404, detail=f"No options found for {package}/{owner}")
        return opt
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# Dedicated unambiguous route + static download-server route
# MUST be defined before parameterized @app.post("/api/options/{package}/{owner}")
@app.post("/api/options-fetch/{package}")
@app.post("/api/options/{package}/download-server")
async def download_server_options(package: str, req: DownloadOptionsRequest | None = None) -> dict[str, Any]:
    try:
        repos = req.repos if req is not None else None
        repo_channels = req.repo_channels if req else {}
        force = req.force if req else False
        res = await asyncio.to_thread(
            options_manager.ensure_app_options,
            package,
            repos=repos,
            force=force,
            repo_channels=repo_channels,
        )
        return res
    except Exception as e:
        logger.error(f"Error ensuring options on server for {package}: {e}", exc_info=True)
        return {
            "success": False,
            "package": package,
            "files": {},
            "repo_statuses": {},
            "logs": [f"[{datetime.now().strftime('%H:%M:%S')}] Server Error: {str(e)}"],
            "error": str(e),
        }


@app.post("/api/options/{package}/{owner}")
async def save_owner_options(package: str, owner: str, req: dict[str, Any], channel: str | None = None) -> dict[str, Any]:
    try:

        patches = req.get("patches", {}) if isinstance(req, dict) else {}
        meta = req.get("meta") if isinstance(req, dict) else None
        req_channel = channel or (req.get("channel") if isinstance(req, dict) else None)
        return options_manager.save_owner_options(package, owner, patches, meta, channel=req_channel)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))



async def _trigger_pipeline(
    package: str | None = None,
    source: str = "manual",
    target_version: str | None = None,
    local_only: bool | None = None,
) -> dict[str, Any]:
    clean_pkg = _validate_package_name(package) if package else None
    clean_ver: str | None = None
    if target_version and target_version.strip():
        if not clean_pkg:
            raise HTTPException(status_code=400, detail="target_version requires a target package.")
        clean_ver = _validate_version_name(target_version)
    if local_only is not None and not clean_pkg:
        raise HTTPException(status_code=400, detail="local_only requires a target package.")

    uncommented = False
    if clean_pkg:
        try:
            uncommented = config_manager.ensure_app_enabled(clean_pkg)
        except Exception as e:
            logger.warning(f"Failed to ensure app '{clean_pkg}' is enabled in config: {e}")
    try:
        res = await runner.trigger_run(
            source=source,
            package=clean_pkg,
            target_version=clean_ver,
            local_only=local_only,
        )
        if isinstance(res, dict):
            res["uncommented"] = uncommented
        return res
    except RuntimeError as e:
        try:
            lock_info = json.loads(str(e))
        except Exception:
            lock_info = {"error": str(e)}

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "A patching pipeline execution is already in progress.",
                "active_lock": lock_info,
                "uncommented": uncommented,
            },
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/run")
async def trigger_run(req: RunRequest | None = None) -> dict[str, Any]:
    target_pkg = req.package if req else None
    src = req.source if req else "manual"
    target_ver = req.target_version if req else None
    local_only = req.local_only if req else None
    return await _trigger_pipeline(package=target_pkg, source=src, target_version=target_ver, local_only=local_only)


@app.post("/api/run/stop")
async def stop_run() -> dict[str, Any]:
    """
    Stops the active pipeline process (SIGINT to process group, like Ctrl+C)
    and releases the execution lock.
    """
    try:
        return await runner.stop_run()
    except Exception as e:
        logger.error(f"Error stopping run: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/run/{package}")
async def trigger_single_package_run(
    package: str,
    target_version: str | None = None,
    local_only: bool | None = None,
) -> dict[str, Any]:
    return await _trigger_pipeline(package=package, source="manual", target_version=target_version, local_only=local_only)


@app.get("/api/run/logs")
async def get_run_logs() -> dict[str, Any]:
    """
    Returns historical and latest log lines for the last pipeline execution.
    """
    return runner.get_last_run_logs()


@app.get("/api/run/debug-log")
async def get_run_debug_log() -> dict[str, Any]:
    """
    Returns the newest detailed automorph_*.log debug log file on disk.
    """
    return runner.get_debug_log()


@app.get("/api/run/summary")
async def get_run_summary() -> dict[str, Any]:
    """
    Returns a structured summary of the last pipeline run (patched apps,
    failed attempts, repositories, and applied patches) aggregated from
    last_run.json, last_run_report.json, and patched.json.
    """
    try:
        return config_manager.get_last_run_summary()
    except Exception as e:
        logger.error(f"Error building last run summary: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/run/stream")
async def stream_logs() -> StreamingResponse:
    """
    Streams pipeline stdout/stderr line-by-line via Server-Sent Events.
    Explicit anti-buffering directives ensure real-time chunk delivery over Ingress & Tunnels.
    """
    sse_headers = {
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(
        runner.log_stream_generator(),
        media_type="text/event-stream",
        headers=sse_headers,
    )


# ---------------------------------------------------------------------------
# Patched APK Directory Browser & File API (/api/files, /repo/files)
# ---------------------------------------------------------------------------

@app.get("/api/files")
async def api_list_patched_files(path: str = "") -> dict[str, Any]:
    """
    Returns structured directory contents of apps/patched/ for the
    Control Center file browser.
    """
    patched_root = (PROJECT_ROOT / "apps" / "patched").resolve()
    target_path = (patched_root / path.strip("/")).resolve()

    # Security check: directory traversal protection
    try:
        target_path.relative_to(patched_root)
    except ValueError:
        raise HTTPException(status_code=403, detail="Forbidden")

    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Directory not found")

    if not target_path.is_dir():
        raise HTTPException(status_code=400, detail="Target path is not a directory")

    dirs = []
    files = []
    total_bytes = 0
    apk_count = 0

    tz = config_manager.get_current_timezone()
    try:
        for entry in target_path.iterdir():
            try:
                st = entry.stat()
                rel = str(entry.relative_to(patched_root))
                if entry.is_dir():
                    # Count child items if accessible
                    child_count = 0
                    try:
                        child_count = sum(1 for _ in entry.iterdir())
                    except Exception:
                        pass
                    dirs.append({
                        "name": entry.name,
                        "path": rel,
                        "url": f"/repo/files/{rel}",
                        "item_count": child_count,
                        "mtime": datetime.fromtimestamp(st.st_mtime, tz=tz).strftime("%Y-%m-%d %H:%M"),
                    })
                else:
                    total_bytes += st.st_size
                    is_apk = entry.suffix.lower() == ".apk"
                    is_result_json = entry.name.lower() == "result.json"
                    if is_apk:
                        apk_count += 1
                    files.append({
                        "name": entry.name,
                        "path": rel,
                        "size": format_bytes(st.st_size),
                        "raw_size": st.st_size,
                        "url": f"/repo/files/{rel}",
                        "mtime": datetime.fromtimestamp(st.st_mtime, tz=tz).strftime("%Y-%m-%d %H:%M"),
                        "is_apk": is_apk,
                        "is_result_json": is_result_json,
                    })
            except Exception:
                pass
    except Exception as e:
        logger.warning(f"Error reading directory {target_path}: {e}")

    dirs.sort(key=lambda x: x["name"].lower())
    files.sort(key=lambda x: (not x["is_apk"], x["name"].lower()))

    rel_path = ""
    breadcrumbs = [{"name": "root", "path": ""}]
    if target_path != patched_root:
        rel_path = str(target_path.relative_to(patched_root))
        parts = [p for p in rel_path.split("/") if p and p != "."]
        acc = ""
        for p in parts:
            acc = f"{acc}/{p}".strip("/")
            breadcrumbs.append({"name": p, "path": acc})

    parent_path = None
    if target_path != patched_root:
        parent_rel = str(target_path.parent.relative_to(patched_root))
        parent_path = "" if parent_rel == "." else parent_rel

    return {
        "current_path": rel_path,
        "parent_path": parent_path,
        "breadcrumbs": breadcrumbs,
        "dirs": dirs,
        "files": files,
        "total_bytes": total_bytes,
        "formatted_total_bytes": format_bytes(total_bytes),
        "apk_count": apk_count,
    }


def _resolve_patched_target(path: str) -> tuple[Path, Path, tuple[str, ...]]:
    """Validates and resolves a non-root relative path inside `apps/patched/`."""
    patched_root = config_manager.resolve_patched_root()
    cleaned = path.strip().strip("/")
    if not cleaned:
        raise HTTPException(status_code=400, detail="Target path cannot be empty or root.")
    target_path = (patched_root / cleaned).resolve()
    try:
        rel = target_path.relative_to(patched_root)
    except ValueError:
        raise HTTPException(status_code=403, detail="Forbidden")
    if target_path == patched_root:
        raise HTTPException(status_code=400, detail="Cannot delete root patched directory.")
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="File or directory not found.")
    return patched_root, target_path, rel.parts


def _summarize_patched_target(target_path: Path, rel_parts: tuple[str, ...]) -> dict[str, Any]:
    """Computes recursive file/dir counts, size, file entries, and patched.json feed impact."""
    is_dir = target_path.is_dir()
    file_count = 0
    dir_count = 0
    total_bytes = 0
    files_list: list[dict[str, Any]] = []

    if is_dir:
        for entry in target_path.rglob("*"):
            try:
                if entry.is_dir():
                    dir_count += 1
                elif entry.is_file():
                    sz = entry.stat().st_size
                    file_count += 1
                    total_bytes += sz
                    files_list.append({
                        "path": entry.relative_to(target_path).as_posix(),
                        "name": entry.name,
                        "size": sz,
                        "formatted_size": format_bytes(sz),
                    })
            except OSError:
                pass
        files_list.sort(key=lambda item: item["path"].lower())
    else:
        file_count = 1
        try:
            total_bytes = target_path.stat().st_size
        except OSError:
            total_bytes = 0
        files_list.append({
            "path": target_path.name,
            "name": target_path.name,
            "size": total_bytes,
            "formatted_size": format_bytes(total_bytes),
        })

    max_entries = 200
    files_truncated = len(files_list) > max_entries
    if files_truncated:
        files_list = files_list[:max_entries]

    affected_versions = config_manager.get_patched_path_impact(rel_parts, target_path)
    return {
        "path": "/".join(rel_parts),
        "name": target_path.name,
        "is_dir": is_dir,
        "file_count": file_count,
        "dir_count": dir_count,
        "total_bytes": total_bytes,
        "formatted_size": format_bytes(total_bytes),
        "files": files_list,
        "files_truncated": files_truncated,
        "affected_versions": affected_versions,
    }


@app.get("/api/files/info")
async def api_get_patched_item_info(path: str) -> dict[str, Any]:
    """Returns recursive file counts, total size, and feed impact for a file/dir in apps/patched/."""
    _, target_path, rel_parts = _resolve_patched_target(path)
    info = _summarize_patched_target(target_path, rel_parts)
    info["pipeline_running"] = runner.is_running or mutex.get_active_lock() is not None
    return info


@app.delete("/api/files")
async def api_delete_patched_item(request: Request, path: str) -> dict[str, Any]:
    """Deletes a file or directory inside apps/patched/ and syncs patched.json & repo feeds."""
    if runner.is_running or mutex.get_active_lock() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete patched files while a patching pipeline run is active.",
        )

    _, target_path, rel_parts = _resolve_patched_target(path)
    info = _summarize_patched_target(target_path, rel_parts)

    if info["is_dir"]:
        shutil.rmtree(target_path)
    else:
        target_path.unlink()

    affected = info["affected_versions"]
    registry_updated, emptied_pkgs = config_manager.remove_versions_from_patched_json(affected)
    for pkg in emptied_pkgs:
        config_manager.cleanup_package_run_state(pkg)

    feeds_rebuilt = False
    if registry_updated:
        feeds_rebuilt = _rebuild_feeds_and_invalidate_cache(_get_base_url(request))
    else:
        global _last_storage_stats, _last_storage_stats_time
        _last_storage_stats = {}
        _last_storage_stats_time = 0.0

    return {
        "status": "deleted",
        "path": info["path"],
        "name": info["name"],
        "is_dir": info["is_dir"],
        "freed_bytes": info["total_bytes"],
        "formatted_freed": info["formatted_size"],
        "registry_updated": registry_updated,
        "feeds_rebuilt": feeds_rebuilt,
    }


@app.api_route("/repo/files", methods=["GET", "HEAD"])
@app.api_route("/repo/files/{subpath:path}", methods=["GET", "HEAD"])
async def serve_patched_files(request: Request, subpath: str = "") -> Response:
    """
    Serves files from apps/patched/.
    - Directories: Redirects browser requests into the Control Center's unified Files view (/#files/...).
    - Files: Serves APKs as downloadable attachments and JSON files inline for viewing
      (or attachment if ?download=1).
    """
    patched_root, target_path = _resolve_patched_path(subpath)

    if not target_path.exists():
        raise HTTPException(status_code=404, detail="File or folder not found")

    if target_path.is_file():
        is_download = request.query_params.get("download") in ("1", "true", "yes")

        if target_path.suffix.lower() == ".apk":
            return _apk_download(target_path)
        elif target_path.suffix.lower() == ".json":
            if is_download:
                return FileResponse(
                    target_path,
                    filename=target_path.name,
                    media_type="application/json",
                )
            else:
                return FileResponse(
                    target_path,
                    media_type="application/json",
                )
        else:
            if is_download:
                return FileResponse(target_path, filename=target_path.name)
            return FileResponse(target_path)

    # Directory access: Seamlessly redirect into dashboard's unified file browser in current window
    rel_path = ""
    if target_path != patched_root:
        rel_path = str(target_path.relative_to(patched_root))

    redirect_target = f"/#/files/{rel_path}" if rel_path else "/#/files"
    return RedirectResponse(url=redirect_target, status_code=status.HTTP_302_FOUND)


def _resolve_patched_path(subpath: str) -> tuple[Path, Path]:
    patched_root = (PROJECT_ROOT / "apps" / "patched").resolve()
    target = (patched_root / subpath.strip("/")).resolve()
    if not target.is_relative_to(patched_root):
        raise HTTPException(status_code=403, detail="Forbidden")
    return patched_root, target


def _apk_download(path: Path) -> FileResponse:
    return FileResponse(path, filename=path.name, media_type="application/vnd.android.package-archive")


def _resolve_delivery_apk(subpath: str) -> Path:
    _, target = _resolve_patched_path(subpath)
    if target.suffix.lower() != ".apk" or not target.is_file():
        raise HTTPException(status_code=404, detail="APK not found")
    return target


@delivery_app.api_route("/repo/files/{subpath:path}", methods=["GET", "HEAD"])
async def serve_delivery_apk(subpath: str) -> FileResponse:
    return _apk_download(_resolve_delivery_apk(subpath))


# ---------------------------------------------------------------------------
# Obtainium & F-Droid Integration Endpoints
# ---------------------------------------------------------------------------

def _get_request_origin(request: Request) -> str:
    """Extracts the external scheme://host visible to the incoming HTTP request."""
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",")[0].strip()
    host = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or request.url.netloc
        or ""
    ).split(",")[0].strip()
    if not host:
        return ""
    return f"{proto}://{host}".rstrip("/")


def _is_routable_origin(url: str | None) -> bool:
    """Returns True if url has a non-loopback hostname that looks client-routable."""
    if not url:
        return False
    try:
        host = (urllib.parse.urlparse(url).hostname or "").strip("[]").lower()
    except Exception:
        return False
    if host in ("", "localhost", "127.0.0.1", "0.0.0.0", "::1"):
        return False
    # Ignore bare single-label container hostnames such as http://automorph:8081
    return "." in host or ":" in host


def _get_base_url(request: Request) -> str:
    """Resolves the reachable delivery URL for Obtainium, F-Droid, and APK links."""
    scripts_dir = str(PROJECT_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import dispatcher

    req_origin = _get_request_origin(request)
    is_delivery_listener = getattr(request, "app", None) is delivery_app

    configured_base = ""
    try:
        sys_settings = config_manager.get_all_settings().get("system", {})
        configured_base = dispatcher.normalize_base_url(
            sys_settings.get("active_base_url") or sys_settings.get("base_url")
        )
    except Exception:
        pass

    # If the client connected directly to the dedicated delivery listener via a routable host
    # (tunnel, reverse proxy, or LAN IP), prefer that reachable delivery origin over any
    # unreachable dashboard/localhost base_url.
    if is_delivery_listener and _is_routable_origin(req_origin):
        return req_origin

    if configured_base and not dispatcher.is_local_url(configured_base):
        return configured_base

    if _is_routable_origin(req_origin) or (req_origin and not dispatcher.is_local_url(req_origin)):
        return req_origin

    try:
        endpoints = dispatcher.resolve_tunnel_endpoints()
        if endpoints and endpoints[0].get("base_url"):
            ep_url = endpoints[0]["base_url"].rstrip("/")
            if not dispatcher.is_local_url(ep_url):
                return ep_url
            configured_base = configured_base or ep_url
    except Exception:
        pass

    return configured_base or req_origin


def _load_deliverable_registry(package: str | None = None) -> dict[str, dict[str, Any]]:
    """Loads patched releases for configured packages whose APKs exist on disk."""
    configured_packages = config_manager.get_configured_packages()
    if package is not None:
        configured_packages.intersection_update({package})

    deliverable: dict[str, dict[str, Any]] = {}
    for name, versions in config_manager.load_patched_registry().items():
        if name not in configured_packages or not isinstance(versions, dict) or not versions:
            continue
        available_versions = {}
        for version, details in versions.items():
            if not isinstance(details, dict):
                continue
            path = urllib.parse.urlparse(details.get("file", {}).get("url", "")).path
            _, separator, subpath = path.partition("/files/")
            if not separator:
                continue
            try:
                _resolve_delivery_apk(urllib.parse.unquote(subpath))
            except HTTPException:
                continue
            available_versions[version] = details
        if available_versions:
            deliverable[name] = available_versions

    # Fallback: pick up configured packages with patched APKs on disk not yet in patched.json
    patched_root = (PROJECT_ROOT / "apps" / "patched").resolve()
    for name in sorted(configured_packages):
        if name in deliverable:
            continue
        pkg_dir = (patched_root / name).resolve()
        if not pkg_dir.is_dir() or not pkg_dir.is_relative_to(patched_root):
            continue
        fallback_versions: dict[str, Any] = {}
        for ver_dir in sorted(pkg_dir.iterdir(), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True):
            if not ver_dir.is_dir():
                continue
            apks = sorted(ver_dir.glob("*.apk"), key=lambda p: p.stat().st_mtime, reverse=True)
            if not apks:
                continue
            apk_path = apks[0]
            try:
                _resolve_delivery_apk(f"{name}/{ver_dir.name}/{apk_path.name}")
            except HTTPException:
                continue
            mtime = apk_path.stat().st_mtime
            fallback_versions[ver_dir.name] = {
                "package": {
                    "patched_package_name": name,
                    "clean_name": name,
                    "source_version_code": int(mtime),
                },
                "file": {
                    "url": f"http://localhost/repo/files/{name}/{ver_dir.name}/{apk_path.name}",
                    "file_name": apk_path.name,
                    "size_bytes": apk_path.stat().st_size,
                },
                "metadata": {
                    "time_ms": int(mtime * 1000),
                },
            }
        if fallback_versions:
            deliverable[name] = fallback_versions

    return deliverable


def _ensure_obtainium_files(base_url: str) -> tuple[Path, Path]:
    """Ensures index-v2.json and obtainium-export.json are present and match current base_url."""
    state_dir = PROJECT_ROOT / "tools" / "automorph-data" / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    export_file = state_dir / "obtainium-export.json"
    index_file = state_dir / "index-v2.json"
    patched_json = state_dir / "patched.json"

    needs_rebuild = False
    clean_base = base_url.rstrip("/")
    expected_repo_url = clean_base if clean_base.endswith("/repo") else f"{clean_base}/repo"
    if not export_file.is_file() or not index_file.is_file():
        needs_rebuild = True
    else:
        try:
            with open(index_file, "r", encoding="utf-8") as f:
                idx = json.load(f)
                if idx.get("repo", {}).get("address") != expected_repo_url:
                    needs_rebuild = True
        except Exception:
            needs_rebuild = True

    if needs_rebuild and patched_json.is_file():
        try:
            scripts_dir = str(PROJECT_ROOT / "scripts")
            if scripts_dir not in sys.path:
                sys.path.insert(0, scripts_dir)
            import manager
            manager.build_all_jsons(state_dir, patched_json, base_url)
        except Exception as e:
            logger.error(f"Error auto-generating Obtainium/FDroid JSONs: {e}")

    return export_file, index_file


@delivery_app.api_route("/repo", methods=["GET", "HEAD"])
async def delivery_root_status() -> JSONResponse:
    """Responds 200 OK on delivery /repo probes without exposing directory listings or dashboard UI."""
    return JSONResponse(
        {
            "service": "AutoMorph Delivery",
            "status": "ok",
            "index": "/repo/index-v2.json",
            "obtainium": "/repo/automorph-obtainium.json",
            "open": "/repo/open",
        },
        headers={"Cache-Control": "no-store"},
    )


@app.api_route("/repo/index-v2.json", methods=["GET", "HEAD"])
@delivery_app.api_route("/repo/index-v2.json", methods=["GET", "HEAD"])
async def serve_fdroid_index(request: Request):
    """
    Serves the F-Droid v2 repository index for Obtainium and F-Droid clients.
    """
    base_url = _get_base_url(request)
    deliverable = _load_deliverable_registry()
    if deliverable:
        scripts_dir = str(PROJECT_ROOT / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import manager
        index_file = PROJECT_ROOT / "tools" / "automorph-data" / "state" / "index-v2.json"
        existing_index = manager.read_json(index_file) if index_file.is_file() else {}
        return JSONResponse(
            manager.FDroid(base_url, deliverable, existing_index or {}).add_package(),
            headers={"Cache-Control": "no-store"},
        )
    _, index_file = _ensure_obtainium_files(base_url)
    if index_file.is_file():
        return FileResponse(index_file, media_type="application/json")
    raise HTTPException(status_code=404, detail="F-Droid repository index not found. No apps patched yet.")


@app.api_route("/repo/automorph-obtainium.json", methods=["GET", "HEAD"])
@app.api_route("/api/obtainium/download", methods=["GET", "HEAD"])
@delivery_app.api_route("/repo/automorph-obtainium.json", methods=["GET", "HEAD"])
async def download_obtainium_export(request: Request):
    """
    Directly downloads the Obtainium import configuration file (automorph-obtainium.json).
    """
    return JSONResponse(
        _load_obtainium_export(request),
        headers={
            "Content-Disposition": 'attachment; filename="automorph-obtainium.json"',
            "Cache-Control": "no-store",
        },
    )


def _load_obtainium_export(request: Request, package: str | None = None) -> dict:
    deliverable = _load_deliverable_registry(package)
    if package is not None and not deliverable:
        raise HTTPException(status_code=404, detail="No patched release available for this package")

    scripts_dir = str(PROJECT_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import manager

    return manager.Obtanium(_get_base_url(request), deliverable).add_package()


@app.api_route("/api/obtainium/export", methods=["GET", "HEAD"])
async def get_obtainium_export(request: Request, package: str | None = None):
    """Return the Obtainium export for the dashboard and mobile deep links."""
    return JSONResponse(_load_obtainium_export(request, package), headers={"Cache-Control": "no-store"})


@app.api_route("/api/obtainium/open", methods=["GET", "HEAD"])
@app.api_route("/repo/open", methods=["GET", "HEAD"])
@delivery_app.api_route("/repo/open", methods=["GET", "HEAD"])
async def open_obtainium_redirect(request: Request, package: str | None = None):
    """
    Web redirect helper for QR code scans that triggers the obtainium:// intent on mobile.
    """
    apps = _load_obtainium_export(request, package).get("apps", [])
    encoded_json = urllib.parse.quote(json.dumps(apps))
    deep_link = f"obtainium://apps/{encoded_json}"
    scope = "this patched application" if package is not None else "your patched applications"
    download_link = "" if package is not None else """
    <div style="margin-top: 24px; padding-top: 16px; border-top: 1px solid rgba(255,255,255,0.08);">
      <a href="/repo/automorph-obtainium.json" style="color: #9ca3af; font-size: 0.85rem; text-decoration: underline;">
        Or download JSON file directly
      </a>
    </div>"""

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Opening Obtainium — AutoMorph</title>
  <style>
    body {{
      background: #0d0e12;
      color: #f3f4f6;
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      min-height: 85vh;
      text-align: center;
      padding: 24px;
      margin: 0;
    }}
    .card {{
      background: #16181f;
      border: 1px solid rgba(255,255,255,0.1);
      border-radius: 16px;
      padding: 32px 24px;
      max-width: 440px;
      width: 100%;
      box-shadow: 0 8px 32px rgba(0,0,0,0.4);
    }}
    .btn {{
      display: inline-block;
      margin-top: 20px;
      padding: 14px 28px;
      background: #20cfce;
      color: #0d0e12;
      font-weight: 700;
      border-radius: 8px;
      text-decoration: none;
      font-size: 1rem;
      transition: background 0.15s;
    }}
    .btn:hover {{
      background: #19b2b1;
    }}
  </style>
  <script>
    window.location.href = "{deep_link}";
  </script>
</head>
<body>
  <div class="card">
    <h2 style="margin: 0 0 12px; color: #20cfce;">Opening Obtainium...</h2>
    <p style="color: #9ca3af; margin: 0 0 20px; font-size: 0.95rem; line-height: 1.5;">
      Importing {scope} into Obtainium on your device.
    </p>
    <a href="{deep_link}" class="btn">Tap Here to Open Obtainium</a>
    {download_link}
  </div>
</body>
</html>"""
    return HTMLResponse(content=html, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------------------
# Manual Original Package Upload API (/api/original/...)
# ---------------------------------------------------------------------------

_PKG_NAME_RE = re.compile(r"^[A-Za-z0-9_.]+$")
_UPLOAD_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_catalog_compat_cache: dict[str, Any] = {
    "mtime": 0.0,
    "known_repos": set(),
    "by_repo_pkg": {},
    "by_pkg_unfiltered": {},
}


def _resolve_original_root() -> Path:
    """Resolves the unpatched original APK root directory from config.yaml or default."""
    resolved = config_manager.resolve_original_root()
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def _validate_package_name(package_name: str) -> str:
    cleaned = package_name.strip()
    if (
        not cleaned
        or not _PKG_NAME_RE.match(cleaned)
        or ".." in cleaned
        or cleaned.startswith(".")
        or cleaned.endswith(".")
    ):
        raise HTTPException(status_code=400, detail="Invalid package name.")
    return cleaned


def _validate_version_name(version_name: str) -> str:
    cleaned = version_name.strip()
    if (
        not cleaned
        or len(cleaned) > 128
        or "\x00" in cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or ".." in cleaned
        or cleaned in (".", "..", ".staging")
    ):
        raise HTTPException(status_code=400, detail="Invalid version name.")
    return cleaned


def _validate_package_ext(ext: str) -> str:
    cleaned = ext.strip().lower().lstrip(".")
    if cleaned not in ("apk", "xapk", "apkm", "apks"):
        raise HTTPException(status_code=400, detail="Only .apk, .xapk, .apkm, and .apks files are supported.")
    return cleaned


def _validate_upload_id(upload_id: str) -> str:
    cleaned = upload_id.strip()
    if not _UPLOAD_ID_RE.match(cleaned):
        raise HTTPException(status_code=400, detail="Invalid upload_id.")
    return cleaned


def _safe_original_path(original_root: Path, *parts: str) -> Path:
    target = original_root
    for part in parts:
        target = target / part
    resolved = target.resolve()
    try:
        resolved.relative_to(original_root.resolve())
    except ValueError:
        raise HTTPException(status_code=403, detail="Forbidden path.")
    if resolved == original_root.resolve():
        raise HTTPException(status_code=400, detail="Invalid target path.")
    return resolved


def _cleanup_stale_upload_parts(version_dir: Path, max_age_seconds: int = 3600) -> None:
    if not version_dir.is_dir():
        return
    cutoff = time.time() - max_age_seconds
    for pattern in ("*.part", "*.chunk"):
        for tmp_file in version_dir.glob(pattern):
            try:
                if tmp_file.stat().st_mtime < cutoff:
                    tmp_file.unlink(missing_ok=True)
            except OSError:
                pass


def _version_number_sort_key(version_str: str) -> tuple[tuple[int, ...], str]:
    cleaned = str(version_str or "").strip()
    m = re.match(r"^[vV]?(\d+(?:[.-]\d+)*)", cleaned)
    nums = tuple(int(d) for d in re.findall(r"\d+", m.group(1))) if m else ()
    return (nums, cleaned.lower())


def _extract_repo_slug(repo_url: str) -> str:
    cleaned = str(repo_url or "").strip().rstrip("/")
    if cleaned.endswith(".git"):
        cleaned = cleaned[:-4]
    m = re.match(r"^https?://(?:www\.)?(?:github|gitlab)\.com/([^/]+/[^/]+)$", cleaned, re.IGNORECASE)
    return m.group(1).lower() if m else ""


def _collect_compat_entries(entry_val: Any, target_map: dict[str, list[str]]) -> None:
    """Extracts package -> [versions] mappings from either dict or list compatibility entries."""
    if isinstance(entry_val, dict):
        for pkg_key, vers in entry_val.items():
            pkg = str(pkg_key or "").strip()
            if not pkg or pkg == "__universal__" or not isinstance(vers, list):
                continue
            bucket = target_map.setdefault(pkg, [])
            for raw_ver in vers:
                ver = str(raw_ver or "").strip()
                if ver and ver not in bucket:
                    bucket.append(ver)
    elif isinstance(entry_val, list):
        for entry in entry_val:
            if not isinstance(entry, dict):
                continue
            pkg = str(entry.get("packageName") or entry.get("package") or "").strip()
            if not pkg or pkg == "__universal__":
                continue
            bucket = target_map.setdefault(pkg, [])
            for target in entry.get("targets") or []:
                if isinstance(target, dict) and target.get("version"):
                    ver = str(target["version"]).strip()
                    if ver and ver not in bucket:
                        bucket.append(ver)


def _get_catalog_compatible_versions(package_name: str, configured_repos: list[str] | None = None) -> list[str]:
    """Reads compatible version strings for a package from morphe_catalog.json, filtered by repo."""
    catalog_file = PROJECT_ROOT / "tools" / "automorph-data" / "state" / "morphe_catalog.json"
    if not catalog_file.is_file():
        return []

    try:
        mtime = catalog_file.stat().st_mtime
        if mtime != _catalog_compat_cache["mtime"]:
            with catalog_file.open("r", encoding="utf-8") as f:
                raw = json.load(f) or {}

            compat_list = raw.get("compatibilities") or []
            known_repos: set[str] = set()
            by_repo_pkg: dict[tuple[str, str], list[str]] = {}
            by_pkg_unfiltered: dict[str, list[str]] = {}

            for entry_val in compat_list:
                _collect_compat_entries(entry_val, by_pkg_unfiltered)

            for bundle in raw.get("bundles") or []:
                if not isinstance(bundle, dict):
                    continue
                repo_slug = str(bundle.get("repo") or "").strip().lower()
                if not repo_slug:
                    continue
                known_repos.add(repo_slug)

                repo_pkg_map: dict[str, list[str]] = {}
                for patch in bundle.get("patches") or []:
                    if not isinstance(patch, dict):
                        continue
                    key_idx = patch.get("compatiblePackagesKey")
                    if isinstance(key_idx, int) and 0 <= key_idx < len(compat_list):
                        _collect_compat_entries(compat_list[key_idx], repo_pkg_map)

                for pkg, vers in repo_pkg_map.items():
                    by_repo_pkg[(repo_slug, pkg)] = vers

            _catalog_compat_cache["mtime"] = mtime
            _catalog_compat_cache["known_repos"] = known_repos
            _catalog_compat_cache["by_repo_pkg"] = by_repo_pkg
            _catalog_compat_cache["by_pkg_unfiltered"] = by_pkg_unfiltered

        repo_slugs = [r.strip().lower() for r in (configured_repos or []) if r and r.strip()]
        cached_known = _catalog_compat_cache["known_repos"]
        if repo_slugs and any(r in cached_known for r in repo_slugs):
            matched: list[str] = []
            for r in repo_slugs:
                for ver in _catalog_compat_cache["by_repo_pkg"].get((r, package_name), []):
                    if ver not in matched:
                        matched.append(ver)
            results = matched
        else:
            results = list(_catalog_compat_cache["by_pkg_unfiltered"].get(package_name, []))

        results.sort(key=_version_number_sort_key, reverse=True)
        return results
    except Exception:
        return []


def _collect_suggested_versions(package_name: str) -> list[dict[str, str]]:
    """Collects likely target versions from config, repo-filtered catalog, built registry, and non-download attempts."""
    suggestions: list[dict[str, str]] = []
    seen: set[str] = set()

    def add_suggestion(ver: Any, label: str) -> None:
        v = str(ver or "").strip()
        if not v or v.lower() in ("latest", "any", "none", "null") or v in seen:
            return
        seen.add(v)
        suggestions.append({"version": v, "label": label})

    # 1. Configured version and repo slugs in config.yaml
    configured_repos: list[str] = []
    try:
        _, raw_cfg = config_manager.load_config_raw()
        for item in (raw_cfg.get("packages") or raw_cfg.get("apps") or []):
            if not isinstance(item, dict):
                continue
            pkg = str(item.get("package_name") or item.get("package") or "").strip()
            if pkg != package_name:
                continue
            if item.get("version"):
                add_suggestion(item.get("version"), "Configured version")
            for repo_entry in item.get("repos") or []:
                url = repo_entry.get("url") if isinstance(repo_entry, dict) else repo_entry
                slug = _extract_repo_slug(str(url or ""))
                if slug and slug not in configured_repos:
                    configured_repos.append(slug)
    except Exception:
        pass

    # 2. Repo-filtered catalog compatible versions (newest first, capped for UI clarity)
    for ver in _get_catalog_compatible_versions(package_name, configured_repos)[:5]:
        add_suggestion(ver, "Compatible")

    # 3. Latest patched versions on record
    try:
        registry = config_manager.load_patched_registry()
        pkg_entry = registry.get(package_name)
        if isinstance(pkg_entry, dict):
            built_vers = sorted(pkg_entry.keys(), key=_version_number_sort_key, reverse=True)
            for ver_name in built_vers[:3]:
                add_suggestion(ver_name, "Last built")
    except Exception:
        pass

    # 4. Non-download-failure run records (skip bogus download targets like 899.9999.999)
    def add_non_download_run_versions(entry: dict[str, Any], target_label: str, attempt_label: str) -> None:
        attempts = [a for a in (entry.get("attempts") or []) if isinstance(a, dict)]
        has_download_failure = any("download" in str(a.get("stage") or "").lower() for a in attempts)
        if not has_download_failure:
            for tv in entry.get("target_versions") or []:
                add_suggestion(tv, target_label)
        for att in attempts:
            stage = str(att.get("stage") or "")
            if "download" in stage.lower():
                continue
            add_suggestion(att.get("version") or att.get("target_version"), attempt_label)

    pkg_run_file = PROJECT_ROOT / "tools" / "automorph-data" / "state" / "package_runs" / f"{package_name}.json"
    if pkg_run_file.is_file():
        try:
            with pkg_run_file.open("r", encoding="utf-8") as f:
                run_data = json.load(f) or {}
            if isinstance(run_data, dict):
                add_non_download_run_versions(run_data, "Target version", "Recent attempt")
        except Exception:
            pass

    last_report_file = PROJECT_ROOT / "tools" / "automorph-data" / "state" / "logs" / "last_run_report.json"
    if last_report_file.is_file():
        try:
            with last_report_file.open("r", encoding="utf-8") as f:
                rep = json.load(f) or {}
            fail_entry = (rep.get("failures") or {}).get(package_name)
            if isinstance(fail_entry, dict):
                add_non_download_run_versions(fail_entry, "Failed target", "Failed attempt")
        except Exception:
            pass

    return suggestions[:8]


_ANDROID_XML_NS = "{http://schemas.android.com/apk/res/android}"


def _get_configured_target_arch(package_name: str) -> str | None:
    try:
        _, raw_cfg = config_manager.load_config_raw()
        global_arch = raw_cfg.get("architecture")
        for item in (raw_cfg.get("packages") or raw_cfg.get("apps") or []):
            if isinstance(item, dict):
                pkg = str(item.get("package_name") or item.get("package") or "").strip()
                if pkg == package_name:
                    return item.get("override_arch") or global_arch
        return global_arch
    except Exception:
        return None


def _extract_apk_metadata(apk_obj: APK) -> dict[str, Any]:
    manifest = apk_obj.get_android_manifest_xml()
    if manifest is None:
        raise ValueError("Uploaded APK has an unparseable AndroidManifest.xml.")

    split_name = manifest.attrib.get("split")
    is_base = split_name is None
    abis = {
        f.split("/")[1]
        for f in apk_obj.get_files()
        if f.startswith("lib/") and f.endswith(".so") and len(f.split("/")) >= 3
    }

    required_splits: set[str] = set()
    split_required = False
    split_types: set[str] = set()

    if is_base:
        r_s_t = manifest.attrib.get(f"{_ANDROID_XML_NS}requiredSplitTypes")
        if r_s_t:
            required_splits = {s.strip() for s in r_s_t.split(",") if s.strip()}
            split_required = True
        else:
            split_required = (
                manifest.attrib.get(f"{_ANDROID_XML_NS}isSplitRequired") == "true"
                or any(
                    md.attrib.get(f"{_ANDROID_XML_NS}name") == "com.android.vending.splits.required"
                    and md.attrib.get(f"{_ANDROID_XML_NS}value") == "true"
                    for md in manifest.iter("meta-data")
                )
            )
    else:
        s_t = manifest.attrib.get(f"{_ANDROID_XML_NS}splitTypes")
        if s_t:
            split_types = {s.strip() for s in s_t.split(",") if s.strip()}

    vc_raw = apk_obj.version_code
    ver_code = int(vc_raw) if isinstance(vc_raw, int) or (isinstance(vc_raw, str) and vc_raw.isdigit()) else None

    return {
        "is_base": is_base,
        "split_name": split_name,
        "package": apk_obj.package,
        "version_name": str(apk_obj.version_name).strip() if apk_obj.version_name else None,
        "version_code": ver_code,
        "abis": abis,
        "split_required": split_required,
        "required_splits": required_splits,
        "split_types": split_types,
    }


def _inspect_uploaded_package(file_path: Path, expected_pkg: str, expected_ext: str = "xapk") -> dict[str, Any]:
    """Validates an uploaded .apk/.xapk/.apkm/.apks using pyaxmlparser and extracts manifest metadata."""
    try:
        with ZipFile(file_path, "r") as zf:
            names = zf.namelist()
            has_root_manifest = "AndroidManifest.xml" in names
            apk_members = [n for n in names if n.lower().endswith(".apk")]

            warnings: list[str] = []
            abis: set[str] = set()
            base_info: dict[str, Any] | None = None

            if has_root_manifest:
                actual_ext = "apk"
            elif apk_members:
                actual_ext = expected_ext if expected_ext in ("xapk", "apkm", "apks") else "xapk"
                found_split_types: set[str] = set()
                for member in apk_members:
                    inner_meta = _extract_apk_metadata(APK(zf.read(member), raw=True))
                    abis.update(inner_meta["abis"])
                    if inner_meta["is_base"]:
                        base_info = inner_meta
                    else:
                        found_split_types.update(inner_meta["split_types"])
                        if inner_meta["package"] and inner_meta["package"] != expected_pkg:
                            raise ValueError(
                                f"Split APK '{member}' belongs to '{inner_meta['package']}', expected '{expected_pkg}'."
                            )

                if base_info is None:
                    raise ValueError(f"Uploaded .{actual_ext} bundle does not contain a base APK.")

                if base_info["split_required"]:
                    req = base_info["required_splits"]
                    if req and not req.issubset(found_split_types):
                        missing = ", ".join(sorted(req - found_split_types))
                        raise ValueError(f"Uploaded .{actual_ext} bundle is missing required split APKs ({missing}).")
                    if not req and len(apk_members) <= 1:
                        raise ValueError(f"Uploaded .{actual_ext} bundle is missing required split APKs.")
            else:
                raise ValueError("Uploaded archive contains neither AndroidManifest.xml nor inner .apk files.")
    except (BadZipFile, OSError):
        raise ValueError("Uploaded file is not a valid ZIP/APK/bundle archive.")

    if actual_ext == "apk":
        base_info = _extract_apk_metadata(APK(str(file_path)))
        abis.update(base_info["abis"])
        if not base_info["is_base"]:
            raise ValueError(
                f"Uploaded file is a split APK ('{base_info['split_name']}'), not a standalone base APK. "
                "Please upload a standalone .apk or full .xapk/.apkm/.apks bundle."
            )
        if base_info["split_required"]:
            warnings.append("Base APK manifest marks splits as required; patching may fail without the full split bundle.")

    assert base_info is not None
    actual_pkg = base_info["package"]
    if actual_pkg != expected_pkg:
        raise ValueError(f"Uploaded package is '{actual_pkg or 'unknown'}', expected '{expected_pkg}'.")

    target_arch = _get_configured_target_arch(expected_pkg)
    if abis and target_arch and target_arch not in ("universal", "all") and target_arch not in abis:
        warnings.append(
            f"ABI mismatch: uploaded package has {', '.join(sorted(abis))}, while {expected_pkg} targets {target_arch}."
        )

    return {
        "actual_ext": actual_ext,
        "package_name": actual_pkg,
        "version_name": base_info["version_name"],
        "version_code": base_info["version_code"],
        "abis": sorted(abis),
        "warnings": warnings,
    }


@app.get("/api/original/{package_name}")
def get_original_package_info(package_name: str) -> dict[str, Any]:
    """Lists uploaded/cached original packages for a package and suggests target versions."""
    pkg = _validate_package_name(package_name)
    original_root = _resolve_original_root()
    pkg_dir = _safe_original_path(original_root, pkg)

    tz = config_manager.get_current_timezone()
    versions_on_disk: list[dict[str, Any]] = []

    if pkg_dir.is_dir():
        for entry in pkg_dir.iterdir():
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            pkg_files = [
                f for f in entry.iterdir()
                if f.is_file() and f.suffix.lower() in (".apk", ".xapk", ".apkm", ".apks")
            ]
            if not pkg_files:
                continue
            # Prefer exact auto-named file first
            pkg_files.sort(key=lambda f: (f.stem != pkg, f.name.lower()))
            primary = pkg_files[0]
            try:
                st = primary.stat()
                versions_on_disk.append({
                    "version": entry.name,
                    "filename": primary.name,
                    "ext": primary.suffix.lower().lstrip("."),
                    "size_bytes": st.st_size,
                    "size": format_bytes(st.st_size),
                    "mtime": datetime.fromtimestamp(st.st_mtime, tz=tz).strftime("%Y-%m-%d %H:%M"),
                    "mtime_ts": st.st_mtime,
                })
            except OSError:
                pass

    def _version_sort_key(item: dict[str, Any]) -> tuple[tuple[int, ...], str, float]:
        nums, ver_lower = _version_number_sort_key(str(item.get("version") or ""))
        return (nums, ver_lower, float(item.get("mtime_ts", 0)))

    versions_on_disk.sort(key=_version_sort_key, reverse=True)
    for item in versions_on_disk:
        item.pop("mtime_ts", None)

    try:
        display_root = str(original_root.relative_to(PROJECT_ROOT))
    except ValueError:
        display_root = str(original_root)

    return {
        "package_name": pkg,
        "original_root": display_root,
        "versions_on_disk": versions_on_disk,
        "suggested_versions": _collect_suggested_versions(pkg),
    }


@app.post("/api/original/upload")
async def upload_original_package(
    request: Request,
    package_name: str,
    ext: str,
    version_name: str = "",
    upload_id: str = "",
    chunk_index: int = 0,
    total_chunks: int = 1,
) -> dict[str, Any]:
    """
    Streams a raw (or chunked) .apk/.xapk upload into staging, inspects it with
    pyaxmlparser on completion, and atomically places it into
    <original_root>/<package_name>/<version_name>/<package_name>.<ext>.
    """
    pkg = _validate_package_name(package_name)
    ver = _validate_version_name(version_name) if version_name.strip() else ""
    clean_ext = _validate_package_ext(ext)
    uid = _validate_upload_id(upload_id) if upload_id else uuid.uuid4().hex[:16]

    if total_chunks < 1 or chunk_index < 0 or chunk_index >= total_chunks:
        raise HTTPException(status_code=400, detail="Invalid chunk_index or total_chunks.")

    original_root = _resolve_original_root()
    staging_dir = _safe_original_path(original_root, pkg, ".staging")
    staging_dir.mkdir(parents=True, exist_ok=True)
    _cleanup_stale_upload_parts(staging_dir)

    part_path = staging_dir / f"{pkg}.{uid}.part"
    chunk_path = staging_dir / f"{pkg}.{uid}.chunk"

    if chunk_index > 0 and not part_path.is_file():
        raise HTTPException(
            status_code=409,
            detail="Upload session not found or expired. Please restart the upload.",
        )

    chunk_bytes = 0
    try:
        with chunk_path.open("wb") as cf:
            async for data in request.stream():
                if data:
                    cf.write(data)
                    chunk_bytes += len(data)
    except Exception as e:
        chunk_path.unlink(missing_ok=True)
        logger.warning(f"Upload stream interrupted for {pkg} (chunk {chunk_index}): {e}")
        raise HTTPException(status_code=499, detail="Upload stream interrupted.")

    if chunk_bytes == 0:
        chunk_path.unlink(missing_ok=True)
        if chunk_index == 0:
            part_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Empty upload chunk received.")

    try:
        if chunk_index == 0:
            chunk_path.replace(part_path)
        else:
            with part_path.open("ab") as pf, chunk_path.open("rb") as cf:
                shutil.copyfileobj(cf, pf, length=1024 * 1024)
            chunk_path.unlink(missing_ok=True)
    except Exception as e:
        chunk_path.unlink(missing_ok=True)
        logger.error(f"Failed assembling upload for {pkg}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed writing uploaded package to disk.")

    if chunk_index < total_chunks - 1:
        return {
            "status": "chunk_received",
            "upload_id": uid,
            "chunk_index": chunk_index,
            "total_chunks": total_chunks,
            "bytes_written": part_path.stat().st_size,
        }

    # Final chunk received: inspect with pyaxmlparser before finalizing
    try:
        inspection = await asyncio.to_thread(_inspect_uploaded_package, part_path, pkg, clean_ext)
    except ValueError as ve:
        part_path.unlink(missing_ok=True)
        if staging_dir.is_dir() and not any(staging_dir.iterdir()):
            staging_dir.rmdir()
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        part_path.unlink(missing_ok=True)
        if staging_dir.is_dir() and not any(staging_dir.iterdir()):
            staging_dir.rmdir()
        logger.error(f"Unexpected error inspecting uploaded package for {pkg}: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to inspect uploaded package.")

    detected_ver = inspection.get("version_name") or ""
    if ver:
        final_ver = ver
        if detected_ver and detected_ver != ver:
            inspection["warnings"].append(
                f"Uploaded file reports version '{detected_ver}', saved under target '{ver}'."
            )
    else:
        if not detected_ver:
            part_path.unlink(missing_ok=True)
            if staging_dir.is_dir() and not any(staging_dir.iterdir()):
                staging_dir.rmdir()
            raise HTTPException(
                status_code=400,
                detail="Could not detect versionName from uploaded file; please enter Target Version manually.",
            )
        try:
            final_ver = _validate_version_name(detected_ver)
        except HTTPException:
            part_path.unlink(missing_ok=True)
            if staging_dir.is_dir() and not any(staging_dir.iterdir()):
                staging_dir.rmdir()
            raise

    actual_ext = inspection.get("actual_ext") or clean_ext
    if actual_ext != clean_ext:
        inspection["warnings"].append(
            f"Detected .{actual_ext} contents inside .{clean_ext} upload; saved as {pkg}.{actual_ext}."
        )

    version_dir = _safe_original_path(original_root, pkg, final_ver)
    version_dir.mkdir(parents=True, exist_ok=True)

    dest_path = version_dir / f"{pkg}.{actual_ext}"
    for cand_ext in ("apk", "xapk", "apkm", "apks"):
        for old_name in (f"{pkg}.{cand_ext}", f"{pkg}-{final_ver}.{cand_ext}"):
            old_file = version_dir / old_name
            if old_file.is_file() and old_file != dest_path:
                old_file.unlink(missing_ok=True)

    part_path.replace(dest_path)
    if staging_dir.is_dir() and not any(staging_dir.iterdir()):
        staging_dir.rmdir()

    final_size = dest_path.stat().st_size

    try:
        rel_dest = str(dest_path.relative_to(PROJECT_ROOT))
    except ValueError:
        rel_dest = str(dest_path)

    logger.info(f"[+] Uploaded base package for {pkg} v{final_ver}: {dest_path} ({format_bytes(final_size)})")
    return {
        "status": "completed",
        "package_name": pkg,
        "version_name": final_ver,
        "filename": dest_path.name,
        "relative_path": rel_dest,
        "size_bytes": final_size,
        "size": format_bytes(final_size),
        "inspection": {
            "package_name": inspection["package_name"],
            "detected_version": detected_ver or None,
            "version_code": inspection["version_code"],
            "abis": inspection["abis"],
            "warnings": inspection["warnings"],
        },
    }


@app.delete("/api/original/upload")
def cancel_original_upload(package_name: str, upload_id: str, version_name: str = "") -> dict[str, Any]:
    """Cleans up temporary .part/.chunk files for a cancelled upload."""
    pkg = _validate_package_name(package_name)
    uid = _validate_upload_id(upload_id)

    original_root = _resolve_original_root()
    candidate_dirs = [_safe_original_path(original_root, pkg, ".staging")]
    if version_name.strip():
        ver = _validate_version_name(version_name)
        candidate_dirs.append(_safe_original_path(original_root, pkg, ver))

    for target_dir in candidate_dirs:
        for suffix in ("part", "chunk"):
            tmp = target_dir / f"{pkg}.{uid}.{suffix}"
            if tmp.is_file():
                tmp.unlink(missing_ok=True)
        if target_dir.is_dir() and not any(target_dir.iterdir()):
            target_dir.rmdir()

    return {"status": "cleaned", "upload_id": uid}


@app.delete("/api/original/{package_name}/{version_name}")
def delete_original_package_version(package_name: str, version_name: str) -> dict[str, Any]:
    """Deletes an uploaded/cached original version directory for a package."""
    pkg = _validate_package_name(package_name)
    ver = _validate_version_name(version_name)
    original_root = _resolve_original_root()
    version_dir = _safe_original_path(original_root, pkg, ver)

    if not version_dir.exists():
        raise HTTPException(status_code=404, detail="Original version folder not found.")

    shutil.rmtree(version_dir)
    pkg_dir = original_root / pkg
    if pkg_dir.is_dir() and not any(pkg_dir.iterdir()):
        pkg_dir.rmdir()

    return {"status": "deleted", "package_name": pkg, "version_name": ver}


# ---------------------------------------------------------------------------
# Static Frontend Serving (Fallback and Standalone Development)
# ---------------------------------------------------------------------------
from fastapi.staticfiles import StaticFiles

class NoCacheStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope: Any) -> Response:
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        resp.headers["Pragma"] = "no-cache"
        return resp

FRONTEND_DIR = PROJECT_ROOT / "web" / "frontend"

@app.get("/favicon.ico", include_in_schema=False)
async def favicon_ico():
    ico_path = FRONTEND_DIR / "favicon.svg"
    if ico_path.is_file():
        return FileResponse(ico_path, media_type="image/svg+xml")
    raise HTTPException(status_code=404, detail="Favicon not found")


@app.get("/report", include_in_schema=True)
@app.get("/build_report.html", include_in_schema=False)
@app.get("/api/run/report", include_in_schema=True)
async def get_build_report():
    """
    Serves the latest full HTML build report generated by the dispatcher.
    """
    report_file = PROJECT_ROOT / "tools" / "automorph-data" / "state" / "reports" / "build_report.html"
    if report_file.is_file():
        return FileResponse(report_file, media_type="text/html")
    raise HTTPException(status_code=404, detail="Build report not found")

LOGO_DIR = PROJECT_ROOT / "Logo"
if LOGO_DIR.is_dir():
    app.mount("/logo", StaticFiles(directory=str(LOGO_DIR)), name="logo")

if FRONTEND_DIR.is_dir():
    app.mount("/", NoCacheStaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
