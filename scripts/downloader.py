import subprocess
import apkpure_fetcher
import apk_signature
import json
import shutil
import requests
import re
import os
from pathlib import Path
from zipfile import ZipFile, BadZipFile, ZIP_DEFLATED
from pyaxmlparser import APK
import logging

logger = logging.getLogger(__name__)

class Downloader:
    def __init__(self, org_path: Path, project_root: Path) -> None:
        self.org_path = org_path
        self.project_root = project_root
        self.sources_file = (project_root / "tools" / "automorph-data" / "app_sources.yaml") if (project_root / "tools" / "automorph-data" / "app_sources.yaml").is_file() else (project_root / "tools" / "app_sources.yaml")
        self.android = "{http://schemas.android.com/apk/res/android}"

#################################
#        DOWNLOAD LOGIC         #
#################################

    def download_package_main(self, package_name: str, target_version: str, target_vc: int | str, arch: str, local_only: bool) -> tuple[dict | None, str | int | None, dict]: 
        logger.info(f"\n[*] {package_name} | v{target_version} | vc: {target_vc} | {arch}")

        package = {}
        outer_dir = self.org_path / package_name / target_version
        split_dir = outer_dir / f"{package_name}"

        exists, version_code, found_dir = self.check_exists(outer_dir, arch, target_version, target_vc, package_name)
        if exists:
            patch_details = {"package_name": package_name, "version_name": target_version, "arch": arch, 'patch_attempt': 0, 'original_dir': found_dir}
            logger.info(f" └── [✓] {package_name} v{target_version} already exists. Compatible with arch: {arch}.")
            package = {package_name: {target_version: {'version_code': version_code, 'arch': arch}}}
            return patch_details, f"{package_name} already exists", package

        if local_only:
            logger.warning(f" └── [!] Local-only run: no valid package found for {package_name} v{target_version}.")
            return None, f"Local package for v{target_version} not found or failed verification", package

        outer_dir.mkdir(parents=True, exist_ok=True)
        is_valid_vc = isinstance(target_vc, int) or (isinstance(target_vc, str) and target_vc.isdigit())

        if is_valid_vc:
            success, reason = self.try_source("gplay", package_name, None, outer_dir, target_version, arch, split_dir, [str(target_vc)])
            if success:
                logger.info(" └── [✓] Ready to patch.")
                patch_details = {"package_name": package_name, "version_name": target_version, "arch": arch, 'patch_attempt': 0}
                package = {
                    package_name: {
                        target_version: {
                            'version_code': int(target_vc),
                            'arch': arch
                        }
                    }
                }
                return patch_details, reason, package
            else:
                logger.warning(f" └── [!] Could not download {package_name} {arch}, v{target_version}, vc: {target_vc} from google. Reason {reason}")
                logger.info(" └── Will attempt to fetch correct package")

        result = apkpure_fetcher.process_package(package_name, target_version, arch, self.sources_file)
        package = self.package_details(result, target_version)
        patch_list, reason = self.download_package(result, outer_dir, split_dir, int(target_vc) if is_valid_vc else None)
        if patch_list and is_valid_vc:
            if package_name in package and target_version in package[package_name]:
                package[package_name][target_version]['version_code'] = int(target_vc)
        return patch_list, reason, package

    def package_details(self, result: dict, target_version: str):
        package = {
            result['package_name']: {
                target_version: {
                    'version_code': result['versioncode'],
                    'arch': result['arch']
                }
            }
        }

        return package

    def download_package(self, result: dict, outer_dir: Path, split_dir: Path, target_vc: int | None = None) -> tuple[dict | None, str | int | None]: 
        success, reason = False, None
        package_name, version_name, version_code, arch, sources, apkmirror_versioncode, apkmirror_url = result['package_name'], result['versionname'], result['versioncode'], result['arch'], result['sources'], result['apkmirror_versioncode'], result['apkmirror_url']
        target_list = [target_vc] if target_vc is not None else []
        version_codes = target_list + [
            v for v in [version_code, apkmirror_versioncode]
            if v is not None and (target_vc is None or str(v) != str(target_vc))
        ]

        for source, link in sources.items():
            if source != "gplay" and not link:
                logger.warning(f" └── [!] No {source} download URL provided for {package_name}")
                continue

            success, reason = self.try_source(source, package_name, link, outer_dir, version_name, arch, split_dir, version_codes)
            
            if success:
                logger.info(" └── [✓] Ready to patch.")
                patch_details = {"package_name": package_name, "version_name": version_name, "arch": arch, 'patch_attempt': 0}
                return patch_details, reason

        logger.warning(f" └── [!] Giving up on {package_name}: {reason}")
        
        return None, reason

    def try_source(self, dl_source: str, package_name: str, link: str | None, outer_dir: Path, version_name: str, arch: str, split_dir: Path, version_codes: list) -> tuple[bool, int | str | None]:
        if not dl_source:
            logger.error(f"Critical error: No dl_source {dl_source}. Exiting...")
            return False, "incorrect dl_source"
        
        elif dl_source != "gplay":
            if not link:
                return False, f"No download URL provided for {dl_source}"
            success, response = self.link_dl(package_name, link, dl_source, outer_dir)
        else:
            success, response = self.gplay_dl(package_name, arch, version_codes, version_name, outer_dir, split_dir)

        if not success:
            return False, response
        if response == "already_exists":
            return True, "already_exists"

        return self.verify_dl(outer_dir, arch, package_name, version_name, version_codes)

#################################
#          DOWNLOADERS          #
#################################

    def gplay_dl(self, package_name: str, arch: str, version_codes: list, version_name: str, outer_dir: Path, split_dir: Path) -> tuple[bool, str | None]:
        goopdl_arch = {"arm64-v8a": "arm64", "armeabi-v7a": "armv7", "arm-v7a": "armv7", "x86": "x86", "x86_64": "x86_64",}
        
        if arch not in goopdl_arch:
            logger.error(f" └── [!] Unsupported architecture: {arch}")
            return False, "unsupported goopdl arch"
        
        arch = goopdl_arch[arch]

        if version_codes:
            found, vc, vn = self.goopdl_inspect(package_name, arch, version_codes, version_name)
        else:
            found, vc, vn = self.goopdl_latest(package_name, arch)
        
        if found and vc is not None and vn == version_name:
            result, reason = self.goopdl(package_name, arch, vc, outer_dir, split_dir)
            
            if result:
                return result, "success"

            else:
                logger.error(" └── [✗] goopdl failed.")
                return False, reason

        else:
            return False, vc

    def goopdl_inspect(self, package_name: str, arch: str, versioncodes: list, version_name: str) -> tuple[bool, str | None, str | None]:
            logger.info(" ├── Inspecting Google Play package...")

            try:
                for versioncode in versioncodes:
                    if versioncode != None:
                        logger.info(f" │    ├── Inspecting version code {versioncode}...")
                        cmd = ["goopdl", "inspect-delivery", package_name, "--arch", arch, "--version", str(versioncode), "--json"]

                    else:
                        logger.info(" │    ├── Inspecting latest version...")
                        cmd = ["goopdl", "inspect-delivery", package_name, "--arch", arch, "--json"]
                        
                    result = subprocess.run(cmd, text=True, capture_output=True)

                    if result.returncode in (130, 143, -2, -15, -9) or result.returncode < 0:
                        logger.critical("\n │    └── [!] Inspection cancelled by user.")
                        raise KeyboardInterrupt("Cancelled by user")
                    if result.returncode == 4:
                        logger.info(" │    │   not available, skipping")
                        continue
                    if result.returncode == 5: 
                        logger.warning(f" │    └── [!] Google Play rate limited: {result.stderr.strip()}")
                        return False, "rate limited", None
                    if result.returncode != 0:
                        logger.error(f" │    └── [!] goopdl failed (exit {result.returncode}): {result.stderr.strip()}")
                        return False, "subprocess error", None

                    try:
                        found = json.loads(result.stdout)
                    except json.JSONDecodeError:
                        logger.error(f" │    └── [!] Could not parse goopdl output: {result.stdout!r}")
                        return False, "json error", None

                    if found.get('package') == package_name and not found.get('architecture_mismatch', False):
                        logger.info(" │    └── [✓] Found package matches name, version and arch...")
                        return True, found['version']['code'], version_name
                    
                    elif found.get('architecture_mismatch'):
                        logger.warning(f" │    └── [!] Architecture mismatch detected by goopdl (delivered: {found.get('delivered_abis')})")
                
                logger.warning(f" └── [✗] Failed to locate matching package on Google Play for {package_name}")
                
                return False, "none found", None

            except FileNotFoundError:
                logger.warning(" └── [!] goopdl is not installed, falling back to next source...")
                return False, "goopdl not found", None
            except KeyboardInterrupt:
                logger.critical(" └── [!] Download cancelled by user.")
                raise

    def goopdl_latest(self, package_name: str, arch: str) -> tuple[bool, str | None, str | None]:
        logger.info(" ├── Inspecting latest Google Play package...")

        cmd = ["goopdl", "latest", package_name, "--arch", arch]

        try:
            result = subprocess.run(cmd, capture_output=True, text=True)
            match = re.search(r"Latest:\s*(\S+)\s*\((\d+)\)", result.stdout)
            if match:
                versionname = match.group(1)
                versioncode = match.group(2)
                return True, versioncode, versionname
            else:
                logger.warning(" └── [!] No match found")
                return False, "no match found", None
        except FileNotFoundError:
            logger.warning(" └── [!] goopdl is not installed, falling back to next source...")
            return False, "goopdl not found", None

    def goopdl(self, package_name: str, arch: str, versioncode: str, outer_dir: Path, split_dir: Path) -> tuple[bool, str]:
        logger.info(" ├── Downloading Google Play package...")

        cmd = ["goopdl", "download", package_name, "--output", str(split_dir), "--arch", arch, "--version", str(versioncode), "--splits"]

        try:
            result = subprocess.run(cmd, check=True, text=True, capture_output=True)
            
            has_split = split_dir.is_dir() and any(split_dir.glob("*.apk"))
            no_split = any(outer_dir.glob("*.apk"))

            if has_split:
                self.make_xapk(split_dir, package_name)

            elif (not has_split and not no_split):
                logger.warning(" └── [!] No APKs downloaded. Google Play skipped or failed. Falling back to APKPure...")
                return False, "no_download"

            return True, "success"

        except FileNotFoundError:
            logger.warning(" └── [!] goopdl is not installed")
            return False, "goopdl not found"

        except subprocess.CalledProcessError as e:
                if e.returncode in (130, 143, -2, -15, -9) or e.returncode < 0:
                    logger.critical("\n └── [!] Download cancelled by user.")
                    raise KeyboardInterrupt("Download interrupted by user")
                error_msg = e.stderr.strip() if e.stderr else "Unknown CLI error"
                logger.error(f" └── [!] goopdl failed (exit code {e.returncode}): {error_msg}")
                return False, error_msg

        except KeyboardInterrupt:
            logger.critical(" └── [!] Download cancelled by user")
            raise

    def link_dl(self, package_name: str, url: str, source: str, outer_dir: Path, chunk_size: int = 128 * 1024) -> tuple[bool, str]:
        logger.info(f" ├── Downloading from {source}...") 

        outer_dir.mkdir(parents=True, exist_ok=True)

        if source == "apkpure":
            is_xapk = "/XAPK/" in url
            dest_file = outer_dir / f"{package_name}.{'xapk' if is_xapk else 'apk'}"
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:120.0) Gecko/20100101"
                    " Firefox/120.0"
                ),
                "Accept": (
                    "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"
                ),
                "Accept-Language": "en-US,en;q=0.5",
                "Accept-Encoding": "gzip, deflate, br",
                "Referer": "https://apkpure.com/",
                "Connection": "keep-alive",
            }

        elif source == "apkcombo":
            dest_file = outer_dir / f"{package_name}.xapk"
            headers = {
                "User-Agent": "curl/8.0.1",
                "Accept": "*/*",
                "Connection": "keep-alive",
            }

        elif source == "GitHub":
            dest_file = outer_dir / f"{package_name}.apk"
            headers = {"User-Agent": "MorpheDownloader"}
            token = os.getenv("GITHUB_TOKEN")
            if token:
                headers["Authorization"] = f"Bearer {token}"

        elif source == "uptodown":
            dest_file = outer_dir / f"{package_name}.xapk"
            headers = {
                "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 16; Pixel 8 Pro Build/BP4A.260205.001)",
                "Accept": "*/*",
            }

        elif source == 'aptoide':
            dest_file = outer_dir / f"{package_name}.apk"
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Linux; Android 14; Pixel 8) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Mobile Safari/537.36"
                ),
                "Accept": "*/*",
                "Connection": "keep-alive",
            }

        elif source == "html":
            dest_file = outer_dir / f"{package_name}.apk"
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),   
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/octet-stream,*/*;q=0.8",  
                "Accept-Language": "en-US,en;q=0.9",   
                "Sec-Ch-Ua": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
                "Sec-Ch-Ua-Mobile": "?0",
                "Sec-Ch-Ua-Platform": '"Windows"',
                "Sec-Fetch-Dest": "document",
                "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Site": "same-origin",
                "Sec-Fetch-User": "?1",          
                "Upgrade-Insecure-Requests": "1",
                "Connection": "keep-alive",
            }

        else:
            return False, f"Unsupported source: {source}"

        temp_file = dest_file.with_suffix(".tmp")

        try:
            logger.info(f" └── Downloading {dest_file.name} from {source}...")
            with requests.get(url, headers=headers, stream=True, timeout=60, allow_redirects=True) as r:
                r.raise_for_status()
                with open(temp_file, "wb") as f:
                    for chunk in r.iter_content(chunk_size=chunk_size):
                        if chunk:
                            f.write(chunk)
            temp_file.replace(dest_file)
            return True, "success"
        
        except Exception as e:
            error_msg = str(e)
            logger.error(f" └── [!] {source} download failed: {error_msg}")

            if temp_file.exists():
                temp_file.unlink()

            return False, error_msg

#################################
#            CHECKS             #
#################################

    def check_exists(self, outer_dir: Path, arch: str, version_name: str, version_code: int | str | None, package_name: str) -> tuple[bool, int | str | None, Path | None]:
        pkg_dir = self.org_path / package_name
        candidates = [outer_dir] if outer_dir.is_dir() else []
        
        normalised_version_name = self.normalise_version_name(version_name) 

        if pkg_dir.is_dir() and normalised_version_name:       
            potentials = [dir for dir in pkg_dir.iterdir() if dir.is_dir()
                        and not dir.name.startswith(".")
                        and dir != outer_dir
                        and self.normalise_version_name(dir.name) == normalised_version_name]

            potentials.sort(key=lambda d: d.stat().st_mtime, reverse=True)
            candidates.extend(potentials)

        for candidate in candidates:       
            bundles = [pkg for extension in ("*.xapk", "*.apkm", "*.apks") for pkg in candidate.glob(extension)]
            candidate_split = candidate / package_name

            if candidate_split.exists() and not bundles:
                self.make_xapk(candidate_split, package_name)

            result, reason = self.verify_dl(candidate, arch, package_name, version_name, [version_code] if version_code is not None else [])
            
            if result:
                return result, reason, candidate

        return False, None, None

    def is_apk(self, xapk: Path) -> tuple[bool, str]:
        try:
            with ZipFile(xapk, "r") as z:  #
                has_manifest = (
                    next((name for name in z.namelist() if name == "AndroidManifest.xml"), None)
                    is not None
                )
                if has_manifest:
                    return True, "is_apk"
                return False, "is_xapk"
            
        except BadZipFile:
            return False, "bad_zip"

    def verify_dl(self, outer_dir: Path, arch: str, package_name: str, version_name: str, version_codes: list) -> tuple[bool, int | str | None]:
        result, reason = False, "verification_failed"
        matched = [
            pkg for extension in ("*.xapk", "*.apkm", "*.apks", "*.apk")
            for pkg in outer_dir.glob(extension)
        ]

        if not matched:
            return False, "no_file_found"

        for candidate in matched:
            result, reason = self.check_package(candidate, arch, package_name, version_name, version_codes[0] if version_codes else None)

            if reason == "is_apk":
                new_apk = candidate.with_suffix(".apk")
                candidate.replace(new_apk)
                logger.info(f" └── Mislabeled XAPK detected: Renamed to {new_apk.name}")
                result, reason = self.check_package(new_apk, arch, package_name, version_name, version_codes[0] if version_codes else None)

            if result:
                return True, reason

            elif isinstance(reason, str) and "incorrect_version" in reason:
                i_version = reason.split("-", 1)[1]
                logger.warning(f" ├── [!] Incorrect version detected ({i_version}). Moving directory...")
                self.move_dir(package_name, outer_dir, i_version)

        return False, str(reason) if isinstance(reason, int) else reason

    def check_package(self, package: Path, arch: str, package_name: str, version_name: str, version_code: int | str | None) -> tuple[bool, str | int | None]:
        is_apk, reason = self.is_apk(package)

        if is_apk and package.suffix.lower() in (".xapk", ".apkm", ".apks"):
            return False, reason

        summary = {}

        try:
            detected_version_code = None

            if is_apk:
                apk_obj = APK(package)
                result, ver_reason = self.inspect_apk(apk_obj, summary, package.name, version_name, version_code)

                if not result:
                    return False, ver_reason

                detected_version_code = ver_reason

            else:
                with ZipFile(package, "r") as outer_xapk:
                    inner_files = outer_xapk.namelist()
                    apk_files = [name for name in inner_files if name.endswith(".apk")]

                    for file in apk_files:
                        apk_obj = APK(outer_xapk.read(file), raw=True)
                        result, ver_reason = self.inspect_apk(apk_obj, summary, file, version_name, version_code)

                        if not result:
                            return False, ver_reason
                        
                        if ver_reason is not None:
                            detected_version_code = ver_reason

            if not any(s.get('is_base_apk') for s in summary.values()):
                return False, "No base apk"

            if any(f.get('split_required') for f in summary.values()):
                if not self.check_splits_exist(summary):
                    return False, "missing splits"
                
            sig_result, sig_reason = self.check_signature(package, package_name)
            if not sig_result:
                return False, sig_reason

            abi_result, abi_reason = self.check_abi_libs(summary, arch)

            if abi_result:
                logger.info(f" ├── Valid {abi_reason} libs verified in nested {package_name}.")
                return True, detected_version_code
            
            elif abi_reason == "no arch libs":
                logger.info(f" ├── No abi libs required for {package_name}.")
                return True, detected_version_code
            
            else:
                logger.info(f" ├── Incorrect abi libs found for {package_name}.")
                return False, abi_reason
                    
        except (BadZipFile, OSError):
                return False, "no_xapk"

    def check_signature(self, package: Path, package_name: str) -> tuple[bool, str]:
        pinned = None
        try:
            pkg_conf = apkpure_fetcher.load_app_sources(self.sources_file, self.project_root).get(package_name)
            if isinstance(pkg_conf, dict):
                pinned = pkg_conf.get("signer_sha256")
        except Exception as e:
            logger.warning(f" ├── [!] Could not read signer_sha256 for {package_name}: {e}")

        result, reason = apk_signature.verify_package(package, package_name, self.project_root, pinned)
        if not result:
            logger.error(f" ├── [✗] Signature check failed for {package.name}: {reason}")
            rejected = package.with_name(package.name + ".rejected")
            try:
                package.replace(rejected)
                logger.error(f" ├── [✗] Moved to {rejected.name}, it will not be patched.")
            except OSError as e:
                logger.error(f" ├── [!] Could not move rejected package: {e}")
            return False, f"signature_check_failed: {reason}"
        return True, reason

    def inspect_apk(self, apk_obj: APK, summary: dict, file: str, version_name: str, version_code: int | str | None) -> tuple[bool, str | int | None]:
        ver_reason = None
        manifest = apk_obj.get_android_manifest_xml()

        if manifest is None:
            return False, "unparseable manifest"

        is_base_apk = manifest.attrib.get("split") is None
        summary.setdefault(file, {})['is_base_apk'] = is_base_apk
        summary[file]['abis'] = {
            f.split("/")[1]
            for f in apk_obj.get_files()
            if f.startswith("lib/") and f.endswith(".so") and len(f.split("/")) >= 3
        }

        if is_base_apk:
            self.check_split_requirements(summary[file], manifest)
            ver_result, ver_reason = self.check_version((apk_obj.version_name, apk_obj.version_code), version_name, version_code)

            if not ver_result:
                return False, ver_reason

        else:
            self.check_split_type(summary[file], manifest)

        return True, ver_reason

    def check_version(self, detected_version: tuple, version_name: str, target_version_code: int | str| None) -> tuple[bool, str | int | None]:
        normalised_detected_version_name = self.normalise_version_name(detected_version[0])
        normalised_target_version_name = self.normalise_version_name(version_name)

        if not detected_version[0]:
            logger.error(" ├── [✗] Failed to parse version_name from manifest")
            return False, "unparseable_version"

        if not (
            detected_version[0] == version_name 
            or normalised_detected_version_name == version_name 
            or (normalised_target_version_name and normalised_target_version_name == normalised_detected_version_name)
            ):
            logger.warning(f" ├── [✗] Base APK target version ({version_name}) does not match (found: {detected_version[0]})")
            return False, f"incorrect_version-{detected_version[0]}"

        logger.info(f" ├── Base APK matches target version ({version_name})")
        detected_version_code = int(detected_version[1]) if isinstance(detected_version[1], int) or (isinstance(detected_version[1], str) and detected_version[1].isdigit()) else None
        target_vc = int(target_version_code) if isinstance(target_version_code, int) or (isinstance(target_version_code, str) and target_version_code.isdigit()) else None

        if detected_version_code and target_vc:
            if detected_version_code != target_vc:
                logger.info(f" ├── [!] Base APK version code does not match target: ({target_version_code})")
                return False, "Version code does not match target version code"

            logger.info(f" ├── Base APK version code matches target version ({target_version_code})")

        else:
            logger.info(f" ├── [!] Unable to compare version codes.")

        return True, detected_version_code

    def check_split_requirements(self, summary: dict, manifest):
        r_s_t = manifest.attrib.get(f"{self.android}requiredSplitTypes")

        if r_s_t:
            summary['required_split_types'] = set(r_s_t.split(","))
            summary['split_required'] = True

        else:
            is_split_req = (
                manifest.get(f"{self.android}isSplitRequired") == "true"
                or any(
                    meta_data.attrib.get(f"{self.android}name") == "com.android.vending.splits.required"
                    and meta_data.attrib.get(f"{self.android}value") == "true"
                    for meta_data in manifest.iter("meta-data")
                )
            )

            summary['split_required'] = is_split_req

    def check_split_type(self, summary: dict, manifest):
        s_t = manifest.attrib.get(f"{self.android}splitTypes")

        if s_t:
            summary['split_type'] = s_t.split(",")

    def check_splits_exist(self, summary: dict) -> bool:
        found_splits = set()

        for data in summary.values():

            if data.get('is_base_apk'):
                required_splits = data.get('required_split_types', set())

            else:
                split_type = data.get('split_type', [])
                found_splits.update(split_type)

        if not required_splits:
            logger.warning(" ├── No requiredSplitTypes in manifest; cannot confirm exact split types.")
            return len(summary) > 1

        return required_splits.issubset(found_splits)
                
    def check_abi_libs(self, summary: dict, arch: str) -> tuple[bool, str]:
        inner_arch = arch.replace('_', '-') if "x86_64" not in arch else "x86_64"
        found_abis = set()

        for data in summary.values():
            found_abis.update(data.get('abis', set()))

        if inner_arch in found_abis:
            return True, inner_arch
        
        if found_abis:
            return False, "incorrect_arch_libs"
        
        return False, "no arch libs"

#################################
#            UTILITY            #
#################################

    def make_xapk(self, split_dir: Path, package_name: str) -> Path:
        output_xapk = split_dir.parent / f"{package_name}.xapk"

        with ZipFile(output_xapk, "w", compression=ZIP_DEFLATED) as z:
                for file_path in split_dir.rglob("*"):
                    if file_path.is_file():
                        relative_path = file_path.relative_to(split_dir)
                        z.write(file_path, arcname=relative_path)
                
        logger.info(f" └── [✓] Successfully created XAPK: {output_xapk}")
        return output_xapk

    def move_dir(self, package_name: str, download_dir: Path, actual_version: str) -> None:
        source_dir = download_dir / package_name
        target_dir = self.org_path / package_name / actual_version / package_name

        if not source_dir.is_dir():
            logger.warning(f" └── [!] Source directory {source_dir} not found. Skipping move.")
            return
        
        if source_dir.resolve() == target_dir.resolve():
            logger.info(f" └── [!] Source and target directories are identical ({source_dir}). Skipping move.")
            return
        
        if target_dir.exists():
            logger.info(f" └── [!] Target {target_dir} already exists. Cleaning up...")
            shutil.rmtree(target_dir, ignore_errors=True)

        destination_dir = self.org_path / package_name / actual_version
        destination_dir.mkdir(parents=True, exist_ok=True)

        logger.info(f" └── Moving {source_dir} -> {destination_dir}...")
        shutil.move(source_dir, destination_dir)

    def normalise_version_name(self, version: str | None) -> str:
        if not version:
            return ""
        
        version = re.sub(r"^[vV](?=\d)", "", version.strip())
        match = (
            re.search(r"(?<![a-zA-Z0-9])(\d+(?:[.-]\d+)+)", version)
            or re.search(r"(\d+(?:\.\d+)+)", version)
        )

        if match:
            core = match.group(1)
            return core.replace("-", ".").rstrip(".")
        
        return re.sub(r"[^0-9a-zA-Z.]+$", "", version)
