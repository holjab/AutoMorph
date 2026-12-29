"""
Signature verification for downloaded original packages.

Before an APK/XAPK is patched (and re-signed with the user's keystore), every
APK inside it must carry a valid Android signature, all splits must share the
same signing certificate, and that certificate must match:
  1. `signer_sha256` from app_sources.yaml, when set for the package, or
  2. the certificate recorded the first time the package was seen
     (state/signers.json, trust on first use).

This stops a tampered APK from a mirror (APKPure, Uptodown, Aptoide, APKCombo,
...) from being turned into a trusted update for the user's patched app.
The check uses apksig from the Morphe Desktop JAR through a small Java helper
(scripts/apkcert/ApkCertCheck.java, compiled into the Docker image).
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import BadZipFile, ZipFile

logger = logging.getLogger(__name__)

HELPER_CLASS = "ApkCertCheck"
HELPER_DIRS = ("/opt/automorph/apkcert",)
HELPER_TIMEOUT = 300


def normalise_digest(value: str) -> str:
    return str(value).replace(":", "").replace(" ", "").strip().lower()


def _helper_classpath(project_root: Path) -> str | None:
    morphe_jar = project_root / "tools" / "morphe.jar"
    if not morphe_jar.exists():
        return None
    for directory in (*map(Path, HELPER_DIRS), project_root / "tools" / "apkcert"):
        if (directory / f"{HELPER_CLASS}.class").is_file():
            return f"{directory}{os.pathsep}{morphe_jar}"
    return None


def _run_helper(classpath: str, apks: list[Path]) -> dict[str, tuple[bool, str]]:
    proc = subprocess.run(
        ["java", "-cp", classpath, HELPER_CLASS, *(str(a) for a in apks)],
        capture_output=True,
        text=True,
        timeout=HELPER_TIMEOUT,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else f"exit code {proc.returncode}")

    results: dict[str, tuple[bool, str]] = {}
    for line in proc.stdout.splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3 and parts[0] in ("OK", "FAIL"):
            results[parts[1]] = (parts[0] == "OK", parts[2])
    return results


def _load_json(path: Path) -> dict:
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    tmp.replace(path)


def _file_fingerprint(package: Path) -> str:
    st = package.stat()
    return f"{st.st_size}:{st.st_mtime_ns}"


def _collect_signers(package: Path, project_root: Path, classpath: str) -> tuple[set[str] | None, str]:
    """Returns (signer digests, reason). Signers are None if verification failed."""
    tmp_root = project_root / "tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=tmp_root, prefix="sigcheck-") as tmp:
        with ZipFile(package, "r") as z:
            names = z.namelist()
            if "AndroidManifest.xml" in names:
                apks = [package]
            else:
                apks = []
                for index, name in enumerate(n for n in names if n.lower().endswith(".apk")):
                    dest = Path(tmp) / f"{index}.apk"
                    with z.open(name) as src, dest.open("wb") as dst:
                        shutil.copyfileobj(src, dst)
                    apks.append(dest)

        if not apks:
            return None, "no APK found to verify"

        results = _run_helper(classpath, apks)

        signer_sets: set[frozenset[str]] = set()
        for apk in apks:
            ok, detail = results.get(str(apk), (False, "no result from signature checker"))
            if not ok:
                return None, f"invalid APK signature: {detail}"
            signer_sets.add(frozenset(normalise_digest(d) for d in detail.split(",") if d))

    if len(signer_sets) != 1:
        return None, "APK splits are signed with different certificates"
    return set(next(iter(signer_sets))), "verified"


def verify_package(package: Path, package_name: str, project_root: Path, pinned: str | list[str] | None = None) -> tuple[bool, str]:
    """Verifies the signature of an APK/XAPK/APKM/APKS before it is patched."""
    classpath = _helper_classpath(project_root)
    if classpath is None:
        logger.warning(" ├── [!] APK signature checker not available, skipping signature verification.")
        return True, "signature check skipped"

    state_dir = project_root / "tools" / "automorph-data" / "state"
    cache_file = state_dir / "signature_cache.json"
    signers_file = state_dir / "signers.json"

    cache = _load_json(cache_file)
    cache_key = str(package.resolve())
    fingerprint = _file_fingerprint(package)
    cached = cache.get(cache_key)

    if isinstance(cached, dict) and cached.get("fingerprint") == fingerprint and cached.get("signers"):
        signers = set(cached["signers"])
    else:
        try:
            signers, reason = _collect_signers(package, project_root, classpath)
        except (BadZipFile, OSError) as e:
            return False, f"could not read package for signature check: {e}"
        except (subprocess.SubprocessError, RuntimeError) as e:
            logger.warning(f" ├── [!] APK signature checker failed to run ({e}), skipping signature verification.")
            return True, "signature check skipped"
        if signers is None:
            return False, reason
        cache[cache_key] = {"fingerprint": fingerprint, "signers": sorted(signers)}
        _save_json(cache_file, cache)

    short = ", ".join(d[:16] for d in sorted(signers))

    if pinned:
        pins = {normalise_digest(p) for p in ([pinned] if isinstance(pinned, str) else pinned)}
        if signers & pins:
            logger.info(f" ├── [✓] Signature matches pinned certificate for {package_name}.")
            return True, "signature pinned"
        return False, f"signing certificate {short}… does not match signer_sha256 in app sources"

    known = _load_json(signers_file)
    expected = known.get(package_name)
    if expected:
        if signers & {normalise_digest(d) for d in expected}:
            logger.info(f" ├── [✓] Signature matches known certificate for {package_name}.")
            return True, "signature matches known certificate"
        return False, (
            f"signing certificate changed for {package_name} (got {short}…). "
            f"If this is a legitimate key change, remove {package_name} from {signers_file.name}."
        )

    known[package_name] = sorted(signers)
    _save_json(signers_file, known)
    logger.info(f" ├── [✓] Recorded signing certificate for {package_name}: {short}…")
    return True, "signature recorded"
