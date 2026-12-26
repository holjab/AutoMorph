from pathlib import Path
from urllib.parse import urlparse
import time
import logging
import json
import itertools
import shutil
import hashlib
from zipfile import ZipFile
from pyaxmlparser.axmlprinter import AXMLPrinter
import re
import apkpure_fetcher
import html

try:
    from migrate_patched_json import migrate_patched_json
except ImportError:
    try:
        from scripts.migrate_patched_json import migrate_patched_json
    except ImportError:
        migrate_patched_json = None

logger = logging.getLogger(__name__)

class Patched:
    def __init__(self, repo_details, detailed_package_list, base_url: str, morphe_location: Path, patched_data: dict, enabled_patches_per_app: dict) -> None:
        self.repo_details = repo_details
        self.detailed_package_list = detailed_package_list
        self.base_url = base_url
        self.morphe_location = morphe_location
        self.patched_data = patched_data
        self.enabled_patches_per_app = enabled_patches_per_app

    def make_patched_data(self, package_name: str, details: dict, morphe_catalogue: dict):
        applied_patches = {}
        patch_aliases = {}
        target_shas = {}
        repos = {}

        bundles = read_json(details['options'])
        results = read_json(details['results_dest'])
        applied_repos = details['repos']
        scanned_repos = details.get('scanned_repos', applied_repos)
        

        for r, ch in scanned_repos.items():
            is_applied = r in applied_repos
            cached_repos = self.repo_details.get(r, {}).get('cached_repos', {})
            cached_mpp = cached_repos.get(ch) or next(iter(cached_repos.values()), None)
            cached_mpp_path = cached_mpp.get('location') if isinstance(cached_mpp, dict) else cached_mpp
            cached_mpp_version = cached_mpp.get('version') if isinstance(cached_mpp, dict) else None
            shas = self.repo_details.setdefault(r, {}).setdefault("shas", {})
            sha = shas.get(ch)

            if not sha and cached_mpp_path:
                sha = self.make_sha(cached_mpp_path)
                shas[ch] = sha

            repos.setdefault(r, {})[ch] = {
                'path': str(cached_mpp_path) if cached_mpp_path else None,
                'version': cached_mpp_version,
                'sha': sha,
                'applied': is_applied
            }

            if is_applied and sha:
                target_shas[sha] = r

        if isinstance(results, dict):
            applied_patches_res = results.get('appliedPatches')
            
            if applied_patches_res:  
                for patch_name in applied_patches_res:
                    repo = None
                    alias = "Unable to detemine alias"
                    patch_options = "Unable to determine patch options"

                    if isinstance(bundles, list):
                        repo, patch_options = self.find_repo(patch_name, bundles, target_shas)
                    
                    repo_info = self.repo_details.get(repo, {})
                    aliases = self.enabled_patches_per_app.get(package_name)

                    if repo and aliases:
                        for al, rs in aliases.items():
                            if rs.get(repo) == patch_name:
                                alias = al
                                
                    applied_patches[patch_name] = {
                        'repo': repo,
                        'owner': repo_info.get('owner') or 'Unknown Owner',
                        'repo_name': repo_info.get('repo_name') or 'Unknown Repo Name',
                        'repo_type': repo_info.get('repo_type') or 'Unknown Repo Type',
                        'options': patch_options,
                        'alias': alias
                    }

        else:
            logger.warning(f"Unable to open results file for {package_name} v{details['version_name']}")    

        for p, alias in self.detailed_package_list[package_name].get("patch_aliases", {}).items():
            if alias:
                patch_aliases.setdefault(alias, []).append(p)    

        package_sha = self.make_sha(details['output_dest'])
        package_size = self.get_size(details['output_dest'])
        vc = details['package'][package_name][details['version_name']]['version_code']
        version_code = int(vc) if vc is not None else 0
        min_sdk = None
        target_sdk = None
        patched_package_name = package_name
        patched_version_code = version_code
        clean_version_name = details['version_name']
        patched_version_name = clean_version_name
        arch = details['arch']

        catalogue_entry = (morphe_catalogue.get('store', {}) or {}).get(package_name) if morphe_catalogue else None
        if not isinstance(catalogue_entry, dict):
            catalogue_entry = {}

        clean_name = catalogue_entry.get('name') or package_name
        icon_url = catalogue_entry.get('iconUrl') or ""
        summary = html.unescape(catalogue_entry.get('description', '').strip()) or "Patched with AutoMorph"


        try:
            with ZipFile(details['output_dest'], 'r') as z:
                root = AXMLPrinter(z.read("AndroidManifest.xml")).get_xml_obj()
                if root is not None:
                    patched_package_name = root.attrib.get("package", package_name)
                    patched_version_code = root.attrib.get("{http://schemas.android.com/apk/res/android}versionCode", version_code)
                    patched_version_name = root.attrib.get("{http://schemas.android.com/apk/res/android}versionName", clean_version_name)

                    uses_sdk = root.find("uses-sdk")
                    if uses_sdk is not None:
                        raw_min = str(uses_sdk.attrib.get("{http://schemas.android.com/apk/res/android}minSdkVersion"))
                        raw_target = str(uses_sdk.attrib.get("{http://schemas.android.com/apk/res/android}targetSdkVersion"))
                        min_sdk = int(raw_min) if raw_min and raw_min.isdigit() else None
                        target_sdk = int(raw_target) if raw_target and raw_target.isdigit() else None
            
        except Exception as e:
            logger.critical(f"\n [!] Failed to read package name from {details['output_dest'].name} - may not function with Obtanium: {e}")
            patched_package_name = package_name
            patched_version_code = version_code

        clean_base = self.base_url.rstrip("/")
        repo_base = clean_base if clean_base.endswith("/repo") else f"{clean_base}/repo"
        relative_path = details['output_dest'].as_posix().split('/patched/', 1)[-1]
        url = f"{repo_base}/files/{relative_path}"

        morphe = re.search(r"(\d+\.\d+\.\d+)", self.morphe_location.resolve().name) 
        morphe_version = morphe.group(1) if morphe else "Unknown"

        self.patched_data.setdefault(package_name, {})[clean_version_name] = {
            'metadata': {
                **details['time'],
                'icon_url': icon_url,
                'summary': summary
            },
            'package': {
                'clean_name': clean_name,
                'source_package_name': package_name,
                'patched_package_name': patched_package_name,
                'patched_version_name': str(patched_version_name),
                'source_version_name': str(details['version_name']),
                'patched_version_code': int(patched_version_code),
                'source_version_code': int(version_code),
                'arch': arch,
                'min_sdk': min_sdk,
                'target_sdk': target_sdk,
            },
            'file': {
                'file_name': details['output_dest'].name,
                'location': str(details['output_dest']),
                'url': url,
                **package_size,
                'sha256': package_sha
            },
            'patch': {
                'applied_patches': applied_patches,
                'patch_aliases': patch_aliases,
                'repos': repos,
                'strat': details['strat'],
                'attempt': details['attempt'],
                'morphe_desktop_version': morphe_version
            }
        }

        
    def find_repo(self, patch: str, bundles: list[dict], target_shas: dict[str, str]) -> tuple[str, dict | None]:
        for bundle in bundles:
            patch_data = bundle.get("patches", {}).get(patch)
            if patch_data and patch_data.get("enabled"):
                found_sha = bundle.get("meta", {}).get("sha256")
                options = patch_data.get("options")
                if found_sha in target_shas:
                    return target_shas[found_sha], options
            
        return "Unable to find repo", None
    
    def make_sha(self, item: Path | dict) -> str:
        sha = hashlib.sha256()

        if isinstance(item, Path):
            with open(item, "rb") as f:
                while chunk := f.read(65536):
                    sha.update(chunk)
        elif isinstance(item, dict):
            sha.update(json.dumps(item, sort_keys=True, default=str).encode("utf-8"))
        else:
            raise TypeError(f"make_sha expects Path or dict, got {type(item).__name__}")

        return sha.hexdigest()

    def get_size(self, package: Path) -> dict[str, int | str]:
        size_in_bytes = package.stat().st_size
        scaled_size = float(size_in_bytes)
        unit = "TB"

        for candidate in ("B", "KB", "MB", "GB"):
            if scaled_size < 1024:
                unit = candidate
                break
            scaled_size /= 1024

        return {
            "size_bytes": size_in_bytes,
            "file_size": f"{scaled_size:.2f} {unit}",
        }
    
class Cleaner:
    def __init__(self, patched_results: dict, patched_dir: Path, original_dir: Path, patched_json: Path, max_original_packages: int, max_patched_packages: int) -> None:
        self.patched_results = patched_results
        self.patched_dir = patched_dir
        self.original_dir = original_dir
        self.patched_json = patched_json
        self.max_original_packages = max_original_packages
        self.max_patched_packages = max_patched_packages

    def clear_old_packages(self) -> None:
        for package_name in list(self.patched_results.keys()):
            logger.info(f"\n[*] {self.max_original_packages} unpatched and {self.max_patched_packages} package(s) allowed on disk. Checking for {package_name}...")
            details = {'patched': {'directory': self.patched_dir / package_name, 'max_packages': self.max_patched_packages}, 'original': {'directory': self.original_dir / package_name, 'max_packages': self.max_original_packages}}

            for key, values in details.items():
                if not values['max_packages']:
                    continue

                directory = values['directory']
                if not directory.is_dir():
                    continue

                version_folders = [d for d in directory.iterdir() if d.is_dir() and not d.name.startswith(".")]

                used_folders = [
                folder for folder in version_folders 
                if any(itertools.chain(folder.glob("*.xapk"), folder.glob("*.apkm"), folder.glob("*.apks"), folder.rglob("*.apk")))
                ]

                if key == 'patched':
                    self.check_patched_json(package_name, used_folders)

                self.check_packages(package_name, values['max_packages'], key, version_folders, used_folders)

    def check_patched_json(self, package_name: str, used_folders: list) -> None:
        versions = self.patched_results.get(package_name)
        if versions:
            used_versions = [x.name for x in used_folders]
            remove_from_json = [version for version in versions if version not in used_versions]
            
            if remove_from_json:
                self.rm_from_patched_json(remove_from_json, package_name)    

    def check_packages(self, package_name: str, max_packages: int, id: str, version_folders: list, used_folders: list) -> None:
        if len(version_folders) <= max_packages:
            logger.info(f" └── [✓] {len(version_folders)} {id} package(s) found. No deletions required.")
            return

        if len(used_folders) <= max_packages:
            logger.info(f" └── [✓] {len(used_folders)} {id} package(s) found. No deletions required.")
            return

        used_folders.sort(key=lambda folder: tuple(int(d) for d in folder.name.lstrip('v').split('.') if d.isdigit()))
        remove_from_json = []

        while len(used_folders) > max_packages:
            used = len(used_folders)
            oldest_package = used_folders.pop(0)
            branch = " └── " if len(used_folders) == max_packages else " ├── "
            logger.info(f"{branch}[!] {used} {id} packages found, removing the oldest: v{oldest_package.name.lstrip('v')}")
            shutil.rmtree(oldest_package)
            if id == 'patched':
                remove_from_json.append(oldest_package.name)

        if id == 'patched' and remove_from_json:
            self.rm_from_patched_json(remove_from_json, package_name)

    def rm_from_patched_json(self, version_names: list, package_name: str) -> None:
        package_data = self.patched_results.get(package_name)

        if not isinstance(package_data, dict):
            logger.warning(f"Package '{package_name}' not found or invalid format.")
            return

        to_remove = False

        for version_name in version_names:
            if package_data.pop(version_name, None) is not None:
                to_remove = True

        if to_remove:
            if not package_data:
                self.patched_results.pop(package_name, None)

            write_json(self.patched_results, self.patched_json)
        
class Obtanium:
    def __init__(self, base_url: str, patched_results: dict, non_patched_json: dict | list | None):
        self.patched_results = patched_results
        self.base_url = base_url
        self.non_patched_sources = non_patched_json

    def add_package(self):
        clean_base = self.base_url.rstrip("/")
        repo_base = clean_base if clean_base.endswith("/repo") else f"{clean_base}/repo"
        ob_export = {'schemaVersion': 2, 'apps': []}

        for package_name, details in self.patched_results.items():
            if not details:
                continue

            sorted_versions = sorted(details.keys(), key=lambda v: details[v]['package'].get('source_version_code', details[v]['package'].get('patched_version_code', 0)), reverse=True)
            latest_version = sorted_versions[0]
            latest_details = details[latest_version]
            patched_package_name = latest_details['package'].get('patched_package_name', package_name)
            additional_settings = {'appIdOrName': patched_package_name, 'versionExtractionRegEx': r'\d+(\.\d+)+'}
            relative_url = urlparse(latest_details['file']['url']).path.lstrip("/")

            if relative_url.startswith("repo/"):
                relative_url = relative_url[len("repo/"):]
            
            apk_url = f"{repo_base}/{relative_url}"
            apk_list = [[latest_details['file']['file_name'], apk_url]]

            app = {
                'id': patched_package_name,
                'name': latest_details['package'].get('clean_name', package_name),
                'author': 'AutoMorph',
                'url': f"{repo_base}?appId={patched_package_name}",
                'latestVersion': latest_version,
                'preferredApkIndex': 0,
                'overrideSource': 'FDroidRepo',
                'additionalSettings': json.dumps(additional_settings),
                'apkUrls': json.dumps(apk_list)
            }

            ob_export['apps'].append(app)

        if not isinstance(self.non_patched_sources, list):
            return ob_export

        patched_apps = {app['id'] for app in ob_export['apps']}
        ob_export['apps'].extend(
            app for app in self.non_patched_sources
            if isinstance(app, dict) and app.get('id') and app['id'] not in patched_apps
        )

        return ob_export

class FDroid:
    def __init__(self, base_url: str, patched_results: dict, indexv2: dict):
        self.time = int(time.time() * 1000)
        self.patched_results = patched_results
        self.base_url = base_url
        self.existing_index = indexv2 or {}

    def add_package(self):
        clean_base = self.base_url.rstrip("/")
        repo_address = clean_base if clean_base.endswith("/repo") else f"{clean_base}/repo"
        
        index = {
            'repo': {
                'name': {
                    'en-US': "AutoMorph"
                },
                'description': {
                    'en-US': "Custom Patched Android Applications Using AutoMorph and Morphe Desktop"
                    },
                'address': repo_address,
                'timestamp': self.time
            },
            'packages': {},
        }
        
        for package_name, details in self.patched_results.items():
            if not details:
                continue

            sorted_details = sorted(details.items(), key=lambda item: item[1]['metadata'].get('time_ms', 0), reverse=True)
            
            for version, v_details in sorted_details:
                patched_package_name = v_details['package'].get('patched_package_name', package_name)
                time = v_details['metadata'].get('time_ms')
                icon_url = v_details['metadata'].get('icon_url')
                changelog = self.generate_changelog(v_details)
          
                if patched_package_name not in index['packages']:
                    added = self.existing_index.get('packages', {}).get(patched_package_name, {}).get('metadata', {}).get('added')
                    
                    index['packages'][patched_package_name] = {
                        'metadata': {
                            'added': added or time,
                            'lastUpdated': time,
                            'name': {
                                'en-US': v_details['package'].get('clean_name', package_name)
                            },
                            'summary': {
                                'en-US': v_details['metadata'].get('summary') or "Patched with AutoMorph"
                            },
                            'authorName': 'AutoMorph',
                            'changelog': changelog,
                        },
                        'versions': {}
                    }
                    
                    if icon_url:
                        index['packages'][patched_package_name]['metadata']['icon'] = {
                            'en-US': {
                                'name': icon_url
                            }
                        }

                file_path = urlparse(v_details['file']['url']).path.lstrip("/")
                if file_path.startswith("repo/"):
                    file_path = file_path[len("repo/"):]

                index['packages'][patched_package_name]['versions'][f"v{version.replace('.', '_')}"] = {
                    'added': time,
                    'file': {
                        'name': file_path,
                        'sha256': v_details['file'].get('sha256'),
                        'size': v_details['file'].get('size_bytes')
                    },
                    'manifest': {
                        'versionName': version,
                        'versionCode': v_details['package'].get('patched_version_code', v_details['package'].get('source_version_code', 0)),
                        'nativecode': [
                            v_details['package'].get('arch')
                        ],
                        "usesSdk": {
                            "minSdkVersion": v_details['package'].get('min_sdk'),
                            "targetSdkVersion": v_details['package'].get('target_sdk')
                        },
                    },
                    'releaseChannels': [
                        'stable'
                    ],
                    'whatsNew': {
                        'en-US': changelog
                    }
                }        

        return index

    def generate_changelog(self, package_details: dict) -> str:
        lines = []
        applied_patches =  package_details['patch'].get('applied_patches') or {}
        patched_time = package_details['metadata'].get('time') or 'Unable to read patching time'
        morphe_version = package_details['patch'].get('morphe_desktop_version') or 'Unable to read morphe desktop version'
        repos = package_details['patch'].get('repos') or {}

        lines.append(f"Patched: {patched_time}")
        lines.append(f"Morphe Desktop Version: {morphe_version}")

        applied_repos = [
            (repo, info.get('version') or 'Unable to read repo version', channel) 
            for repo, details in repos.items() 
            for channel, info in details.items()
            if info.get('applied', False)
        ]

        lines.append(f"\nPatch Sources ({len(applied_repos)}):")
        for i in applied_repos:
            lines.append(f"• {i[0]} v{i[1]} ({i[2]})")

        lines.append(f"\nApplied Patches ({len(applied_patches)}):")
        for patch, d in applied_patches.items():
            owner = d.get('owner') or 'Unable to find owner'
            lines.append(f"• {patch} - {owner}")

        return "\n".join(lines) or "Error creating changelog."

def main(patched: dict, repo_details: dict, detailed_package_list, base_url: str, morphe_location: Path, state_dir: Path, enabled_patches_per_app: dict):
    patched_data = {}
    patched_json = state_dir / "patched.json"
    morphe_catalogue = state_dir / "morphe_catalog.json"

    if patched_json.is_file():
        if migrate_patched_json:
            migrate_patched_json(patched_json)
        patched_data = read_json(patched_json) or {}

    if not isinstance(patched_data, dict):
        patched_data = {}

    p = Patched(repo_details, detailed_package_list, base_url, morphe_location, patched_data, enabled_patches_per_app)
    
    if not morphe_catalogue.is_file():
        apkpure_fetcher.get_morphe_catalog(force_refresh=True)
    
    catalogue = read_json(morphe_catalogue)
    if not isinstance(catalogue, dict):
        catalogue = {}

    for package_name, details in patched.items():
        try:
            p.make_patched_data(package_name, details, catalogue)
        except Exception as e:
            logger.error(
                f"[!] Failed to generate metadata for {package_name} v{details.get('version_name')}: {e}", 
                exc_info=True
            )

    write_json(p.patched_data, patched_json)

def remake_patched(project_root: Path, base_url: str, patched_json: Path, patched_dir: Path):
    morphe_log = project_root / "tools" / "morphe-data" / "patched-apps.json"

    if not patched_dir.is_dir():
        return False

    recovered = 0
    patched_data = read_json(patched_json)
    if not isinstance(patched_data, dict):
        patched_data = {}

    if morphe_log.is_file():
        data = read_json(morphe_log)

        if not isinstance(data, dict):
            data = {}

        for rec in data.get("records", []):
            apk_path = Path(rec.get("outputApkPath", ""))
            if not apk_path.is_file():
                continue
            pkg = rec.get("packageName")
            ver = rec.get("apkVersion")
            arch = apk_path.stem.split('_')[-2]
            if not pkg or not ver:
                continue

            if pkg in patched_data and ver in patched_data[pkg]:
                continue

            size_bytes = rec.get("outputApkSize") or apk_path.stat().st_size
            size_mb = size_bytes / (1024 * 1024)
            size_str = f"{size_mb:.2f} MB" if size_mb >= 1 else f"{size_bytes / 1024:.2f} KB"
            
            time_ms = rec.get("patchedAt") or int(apk_path.stat().st_mtime * 1000)
            time_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time_ms / 1000))
            
            clean_base = base_url.rstrip("/")
            repo_base = clean_base if clean_base.endswith("/repo") else f"{clean_base}/repo"
            rel_path = apk_path.as_posix().split("/patched/", 1)[-1]

            patched_data.setdefault(pkg, {})[ver] = {
                "metadata": {"time": time_str, "time_ms": time_ms},
                "package": {
                    "clean_name": rec.get("displayName", pkg),
                    "source_package_name": pkg,
                    "patched_package_name": rec.get("currentPackageName", pkg),
                    "patched_version_name": str(ver),
                    "source_version_name": str(ver),
                    "patched_version_code": int(rec.get("apkVersionCode") or 0),
                    "source_version_code": int(rec.get("apkVersionCode") or 0),
                    "arch": arch,
                    "min_sdk": None,
                    "target_sdk": None,
                },
                "file": {
                    "file_name": apk_path.name,
                    "location": str(apk_path),
                    "url": f"{repo_base}/files/{rel_path}",
                    "size_bytes": size_bytes,
                    "file_size": size_str,
                    "sha256": rec.get("outputApkSha256", ""),
                },
                "patch": {
                    "applied_patches": {},
                    "patch_aliases": {},
                    "repos": {},
                    "strat": 1,
                    "attempt": 1,
                    "morphe_desktop_version": rec.get("patchedWithMorpheVersion", "Unknown"),
                },
            }
            recovered += 1

    if recovered > 0 or (patched_data and not patched_json.is_file()):
        write_json(patched_data, patched_json)
        logger.info(f" └── [✓] State self-healed: Indexed {recovered} patched APKs into patched.json")
        return True

    return False

def clean(max_original_packages: int, max_patched_packages:int, original_dir: Path, patched_dir: Path, patched_json: Path) -> None:
    if migrate_patched_json and patched_json.is_file():
        migrate_patched_json(patched_json)
    patched_results = read_json(patched_json)

    if not isinstance(patched_results, dict) and patched_results is not None:
        patched_results = {}

    if patched_results is not None:
        cleaner = Cleaner(patched_results, patched_dir, original_dir, patched_json, max_original_packages, max_patched_packages)

    if patched_results is not None and (max_original_packages or max_patched_packages):
        cleaner.clear_old_packages()

def clear_logs(log_dir: Path, max_logs: int):
    current_logs = list(log_dir.glob("automorph_*.log"))
    current_logs.sort(key=lambda l: l.name)

    while len(current_logs) > max_logs:
        branch = " └── " if len(current_logs) == max_logs else " ├── "
        logger.info(f"{branch}[!] {len(current_logs)} logs found, removing the oldest")
        oldest_log = current_logs.pop(0)
        oldest_log.unlink(missing_ok=True)

def build_all_jsons(state_dir: Path, patched_json: Path, base_url: str) -> None:
    to_write = {}
    indexv2 = state_dir / "index-v2.json"
    non_patched_sources = state_dir / "non_patched_sources.json"

    if migrate_patched_json and patched_json.is_file():
        migrate_patched_json(patched_json)
    patched_results = read_json(patched_json)
    existing_index = read_json(indexv2)

    if not isinstance(patched_results, dict):
        patched_results = {}

    if not isinstance(existing_index, dict):
        existing_index = {}

    non_patched_json = read_json(non_patched_sources)

    fdroid = FDroid(base_url, patched_results, existing_index)
    indexv2_data = fdroid.add_package()
    to_write['index-v2_data'] = {'data': indexv2_data, 'file': indexv2}

    obtanium = Obtanium(base_url, patched_results, non_patched_json)
    ob_export = obtanium.add_package()
    to_write['ob_export'] = {'data': ob_export, 'file': state_dir / "obtainium-export.json"}

    for i in to_write.values():
        write_json(i['data'], i['file'])

def read_json(file: Path) -> dict | list | None:
    try:
        with open(file, "r", encoding="utf-8") as r:
            results = json.load(r)
            return results
    except FileNotFoundError:
        logger.warning(f"File not found: {file}")
        return
    except json.JSONDecodeError:
        logger.warning(f"Unable to parse invalid JSON in {file}")
        return

def write_json(data: dict, file: Path) -> None:
    with open(file, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)