import json
import os
import re
import requests
import hashlib
import subprocess
import urllib.parse
from pathlib import Path
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

class Morphe:

    def __init__(self, project_root: Path, original_dir: Path, detailed_app_list: dict[str, dict], repo_details: dict[str, dict], low_spec_mode: bool, force: bool, base_url: str, patched_data: dict[str, dict[str, dict]]) -> None:
        self.project_root = project_root
        self.repo_details = repo_details
        self.low_spec_mode = low_spec_mode
        self.detailed_package_list = detailed_app_list
        self.force = force
        self.base_url = base_url
        self.patched_data = patched_data
        
        self.options_dir = project_root / "tools" / "automorph-data" / "options"
        self.original_dir = original_dir
        self.state_dir = project_root / "tools" / "automorph-data" / "state" 
        self.morphe_location = project_root / "tools" / "morphe.jar"
        
        self.repo_versions_json = self.state_dir / "repo_versions.json"
        self.options_checksum_json = self.state_dir / "options_checksum.json"

        self.repo_search: dict[str, dict[str, set[str]]] = {}
        self.enabled_patches_per_app: dict[str, dict[str, dict[str, str]]]

    def get_cached_repo(self, repo: str, channel: str, warn_missing: bool = True) -> Path | None:
        owner = self.repo_details[repo]['owner']
        repo_name = self.repo_details[repo]['repo_name']
        cached_repo_dir = self.project_root / "tools" / "morphe-data" / "patches" / f"{owner}-{repo_name}"

        if not cached_repo_dir.is_dir():
            if warn_missing:
                logger.error(f"\n[!] Skipping options for '{owner}/{repo_name}': cache directory does not exist.")
            return None

        pattern = re.compile(rf"^\d+(?:\.\d+)*_{re.escape(channel)}_.+\.mpp$")
        for cached_repo in cached_repo_dir.glob("*.mpp"):
            if pattern.match(cached_repo.name):
                version = cached_repo.name.split("_", 1)[0]
                self.repo_details[repo].setdefault('cached_repos', {})[channel] = {
                    'location': cached_repo,
                    'version': version                    
                }
                return cached_repo
            
        if warn_missing:
            logger.warning(f" └── [!] No cached {channel} .mpp bundle found for '{owner}/{repo_name}'.")

        return None

#################################
#             MAIN              #
#################################

    def package_req_main(self) -> tuple[dict[str, dict[str, dict]], dict] | None:
        self.repo_search = self.scan_updates()

        if self.force:
            (package_name, details), = self.detailed_package_list.items()
            self.repo_search = {repo: {ch: {package_name}} for repo, ch in details["repos"].items()}
        
        if not self.repo_search:
            logger.info("\n[✓] No updated option files or new/updated repos found.\n Exiting...")
            return None

        enabled_patches_per_app, all_enabled_repos = self.options_main()
        package_version_req, enabled_patches_per_app_versions = self.get_patch_versions_main(enabled_patches_per_app, all_enabled_repos)
        return package_version_req, enabled_patches_per_app_versions

#################################
#    FIND NEW/UPDATED REPOS     #
#################################

    def scan_updates(self) -> dict[str, dict[str, set[str]]]:
        new_repo_versions = self.find_repo_version()

        if new_repo_versions is None:
            return {}

        updated_repos = self.check_repo_update(new_repo_versions)

        if updated_repos:
            self.build_repo_cache(updated_repos)  
            self.write_repo_versions_json(new_repo_versions)
        
        for repo, details in self.repo_details.items():
            for channel in details['channels']:
                self.get_cached_repo(repo, channel, warn_missing=False)

        for package in self.detailed_package_list:
            if self.check_repo_version(package):
                for repo, channel in self.detailed_package_list[package]['repos'].items():
                    updated_repos.setdefault(repo, {}).setdefault(channel, set()).add(package)

        if all(repo in updated_repos for repo in self.repo_details):
            return updated_repos
        
        return self.check_options_change(updated_repos)

    def find_repo_version(self) -> dict[str, dict[str, list[str]]] | None:
        repo_version = {}
        token = os.getenv("GITHUB_TOKEN")

        for repo in self.repo_details:
            owner = self.repo_details[repo]['owner']
            repo_name = self.repo_details[repo]['repo_name']

            if not owner or not repo_name:
                logger.error(f"Unable to find owner or repo of {repo}")
                return None

            self.make_api_urls(repo, token)

            for api_url in self.repo_details[repo]['api_urls']:
                try:
                    headers = self.repo_details[repo]['headers']
                    response = requests.get(api_url, headers=headers, timeout=10)
                    if response.status_code == 200:
                        if api_url.endswith("/latest"):
                            version = re.findall(r"\d+", response.json().get("tag_name", ""))
                            repo_version.setdefault(repo, {})['latest'] = version
                            self.repo_details[repo]['channels']['latest'] = version

                        else:
                            version = re.findall(r"\d+", js[0].get("tag_name", "")) if (js := response.json()) else []
                            repo_version.setdefault(repo, {})['pre-release'] = version
                            self.repo_details[repo]['channels']['pre-release'] = version

                    elif response.status_code == 404:
                        logger.warning(" └── [!] 404 error")
                    response.raise_for_status()

                except requests.exceptions.RequestException as e:
                    logger.error(f" └── [!] Failed checking release for {owner}/{repo}: {e}")

        return repo_version

    def make_api_urls(self, repo: str, token: str | None) -> None:
        owner = self.repo_details[repo]['owner']
        repo_name = self.repo_details[repo]['repo_name']
        repo_type = self.repo_details[repo]['repo_type']
        repo_options = self.repo_details[repo]['channels']

        if repo_type == 'github' or repo_type == 'gitlab':
            headers = {
                "User-Agent": "MorpheUpdater",
                "Accept": "application/json",
            }
        else:
            logger.warning(f" └── [✗] Unknown repo type: {repo_type} for {owner} - {repo_name}")
            return            

        if len(repo_options) == 1:
            if 'latest' in repo_options:
                if repo_type == 'github':
                    api_urls = [f"https://api.github.com/repos/{owner}/{repo_name}/releases/latest"]
                    if token:
                        headers["Authorization"] = f"Bearer {token}"

                else:
                    project_path = urllib.parse.quote(f"{owner}/{repo_name}", safe="")
                    api_urls = [f"https://gitlab.com/api/v4/projects/{project_path}/releases/permalink/latest"]
            
            elif 'pre-release' in repo_options:
                if repo_type == 'github':
                    api_urls = [f"https://api.github.com/repos/{owner}/{repo_name}/releases"]
                    if token:
                        headers["Authorization"] = f"Bearer {token}"

                else:
                    project_path = urllib.parse.quote(f"{owner}/{repo_name}", safe="")
                    api_urls = [f"https://gitlab.com/api/v4/projects/{project_path}/releases"]
        
        else:
            if repo_type == 'github':
                api_urls = [
                    f"https://api.github.com/repos/{owner}/{repo_name}/releases/latest",
                    f"https://api.github.com/repos/{owner}/{repo_name}/releases"
                ]
                if token:
                    headers["Authorization"] = f"Bearer {token}"

            else:
                project_path = urllib.parse.quote(f"{owner}/{repo_name}", safe="")
                api_urls = [
                    f"https://gitlab.com/api/v4/projects/{project_path}/releases/permalink/latest",
                    f"https://gitlab.com/api/v4/projects/{project_path}/releases"
                ]

        self.repo_details[repo].update({'api_urls': api_urls, 'headers': headers})

    def check_repo_update(self, new_repo_versions: dict[str, dict[str, list[str]]]) -> dict[str, dict[str, set[str]]]:
        repo_search = {} 

        if self.repo_versions_json.is_file():
            logger.info("[*] Checking for repo updates...")

            with open(self.repo_versions_json, "r", encoding="utf-8") as f:
                cached_data = json.load(f)
                
                for repo in self.repo_details:
                    owner = self.repo_details[repo]['owner']

                    if repo not in cached_data:
                        logger.info(f" └── [!] {owner} repo is new. Will add to updated repos list")
                        repo_search.setdefault(repo, {}).update(self.check_repo("new", repo))
                        continue

                    if repo not in new_repo_versions:
                        logger.warning(f" └── [✗] {owner} repo missing from parsed versions. Skipping.")
                        continue

                    for channel in self.repo_details[repo]['channels']:
                        if channel not in cached_data[repo]:
                            logger.info(f" └── [!] {owner} repo channel: {channel} is new. Will add to updated repos list")
                            repo_search.setdefault(repo, {}).update(self.check_repo(channel, repo))
                            continue

                        cached_version = tuple(int(n) for n in cached_data[repo].get(channel, ""))
                        new_version = tuple(int(n) for n in new_repo_versions[repo].get(channel, []))

                        cached_mpp = self.get_cached_repo(repo, channel, warn_missing=False)

                        if cached_mpp is None:
                            logger.info(f" └── [!] Missing or legacy cached bundle for {owner} - {channel}. Will add to updated repos list.")
                            repo_search.setdefault(repo, {}).update(self.check_repo(channel, repo))
                            continue

                        disk_version = tuple(int(n) for n in cached_mpp.name.split("_", 1)[0].split("."))

                        if new_version and (new_version > cached_version or new_version > disk_version):
                            logger.info(f" └── [!] New repo version for {owner} repo - {channel} branch. Will add to updated repos list.")
                            repo_search.setdefault(repo, {}).update(self.check_repo(channel, repo))
                            continue

                        if channel not in repo_search.get(repo, {}):
                            logger.info(f" └── [✓] Latest versions of {owner} - {channel} already used.")
      
        else:
            logger.info(f"[*] No repo_versions.json found. Adding all repos to updated repos list...")
            for repo in self.repo_details:
                repo_search.setdefault(repo, {}).update(self.check_repo("new", repo))

        return repo_search

    def build_repo_cache(self, updated_repos: dict[str, dict[str, set[str]]]) -> None:
        for repo in updated_repos:
            owner = self.repo_details[repo]['owner']
            repo_name = self.repo_details[repo]['repo_name']
            repo_type = self.repo_details[repo]['repo_type']
            api_urls = self.repo_details[repo]['api_urls']
            headers = self.repo_details[repo]['headers']

            for api_url in api_urls:
                channel = 'latest' if api_url.endswith("/latest") else 'pre-release'
                
                if channel not in updated_repos[repo]:
                    continue

                try:
                    res = (requests.get(api_url, headers=headers, timeout=15))
                    res.raise_for_status()
                    response = res.json()
                except requests.exceptions.RequestException as e:
                    status = getattr(getattr(e, "response", None), "status_code", None)
                    if status == 404:
                        logger.error(f" └── [!] Repo or release not found (404) for '{owner}/{repo_name}'. Skipping...")
                    else:
                        logger.error(f" └── [!] Failed checking release for '{owner}/{repo_name}': {e}")
                    continue

                if repo_type == 'github':
                    if channel == 'pre-release':
                        asset_list = response[0].get("assets", []) if response else []
                        tag_name = response[0].get("tag_name", "") if response else ""
                    else:   
                        asset_list = response.get("assets", []) if response else []
                        tag_name = response.get("tag_name", "") if response else ""
                elif repo_type == 'gitlab':
                    asset_list = response.get("assets", {}).get("links", [])

                mpp_asset = next((a for a in asset_list if a.get("name", "").endswith(".mpp")), None)

                if mpp_asset:
                    if repo_type == 'github':
                        download_url = mpp_asset["browser_download_url"]
                    elif repo_type == 'gitlab':
                        download_url = mpp_asset["direct_asset_url"]
                    file_name = mpp_asset["name"]
                else:
                    logger.error("No .mpp asset found in release.")
                    continue    

                ver = self.repo_details[repo]['channels'].get(channel)

                if not isinstance(ver, list) or not ver:
                    ver = re.findall(r"\d+", tag_name) if repo_type == 'github' else []

                id = ".".join(ver)
                dest = self.project_root / "tools" / "morphe-data" / "patches" / f"{owner}-{repo_name}" / f"{id}_{channel}_{file_name}"

                dest.parent.mkdir(parents=True, exist_ok=True)
                dl_headers = {"User-Agent": "MorpheDownloader"}

                try:
                    with requests.get(download_url, headers=dl_headers, stream=True, timeout=60) as r:
                        r.raise_for_status()
                        tmp_path = dest.with_suffix(".tmp")
                        with open(tmp_path, "wb") as f:
                            for chunk in r.iter_content(chunk_size=128 * 1024):
                                if chunk:
                                    f.write(chunk)
                    
                        tmp_path.replace(dest)

                        channel_pattern = re.compile(rf"^\d+(?:\.\d+)*_{re.escape(channel)}_.+\.mpp$")
                        legacy_pattern = re.compile(r"^v?\d+(?:\.\d+)*__.*\.mpp$")
                        for item in dest.parent.iterdir():
                            if item.is_file() and item != dest:
                                if channel_pattern.match(item.name) or legacy_pattern.match(item.name):
                                    item.unlink(missing_ok=True)

                        logger.info(f" └── [✓] Download complete for '{owner}': {dest.name}")
                
                except requests.exceptions.RequestException as e:
                    logger.error(f" └── [!] Download failed for '{file_name}': {e}")
                    
                    if "tmp_path" in locals() and tmp_path.exists():
                        tmp_path.unlink(missing_ok=True)
                    
                    continue

    def check_options_change(self, updated_repos: dict[str, dict[str, set[str]]]) -> dict[str, dict[str, set[str]]]:
        logger.info(f"\n[*] Checking for updates to options files...")

        repo_options_list = []
        for app, details in self.detailed_package_list.items():
            app_options_dir = self.options_dir / app
            expected_repos = details.get('repos', [])

            for repo, channel in expected_repos.items():
                if repo in self.repo_details:
                    expected_options = app_options_dir / f"{self.repo_details[repo]['owner']}_options_{channel}.json"
                    if not expected_options.is_file():
                        updated_repos.setdefault(repo, {}).setdefault(channel, set()).add(app)
                    else:
                        repo_options_list.append(expected_options)

        checksums = self.generate_checksum(repo_options_list)

        try: 
            with open(self.options_checksum_json) as f:
                cached_checksums = json.load(f)

        except FileNotFoundError:
            logger.info(f" └── [!] No checksum json found. Will add all repos to update repos list...")
            for repo in self.repo_details:
                updated_repos.setdefault(repo, {}).update(self.check_repo("new", repo))
            return updated_repos

        for options_json, checksum in checksums.items():
            cached_checksum = cached_checksums.get(options_json)
            if cached_checksum is None:
                for k, v in cached_checksums.items():
                    if k.endswith(options_json):
                        cached_checksum = v
                        break

            if checksum != cached_checksum:
                options_file = options_json.split("/")[-1]
                package_name = options_json.split("/")[-2]
                options_owner = re.sub(r"_options_(latest|pre-release)\.json$", "", options_file)
                owner_to_repo = {d['owner']: r for r, d in self.repo_details.items()}

                logger.info(f" └── [!] Options file '{package_name}/{options_file}' has changed. Will add to update repos list.")
        
                if options_owner not in owner_to_repo:
                    logger.warning(f" └── [!] Could not locate repo for '{options_owner}'. Skipping...")
                    continue
                matched_repo = owner_to_repo[options_owner]
                channel = self.detailed_package_list[package_name]['repos'][matched_repo]
                updated_repos.setdefault(matched_repo, {}).setdefault(channel, set()).add(package_name)

        return updated_repos
                    
    def write_repo_versions_json(self, new_repo_versions: dict[str, dict[str, list[str]]]) -> None:
        logger.info("\n[*] Updating/creating repo version cache...")

        try:
            with open(self.repo_versions_json, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            logger.info(" └── [!] Updating repo version cache...")
            self.repo_versions_json.parent.mkdir(parents=True, exist_ok=True)
            data = {}

        data = {k: v for k, v in data.items() if isinstance(v, dict)} # only needed for migration

        for repo, channels in new_repo_versions.items():
            if not isinstance(data.get(repo), dict):
                data[repo] = {}

            for channel, version in channels.items():
                if version:
                    data[repo][channel] = version

        try:
            with open(self.repo_versions_json, "w", encoding="utf-8") as fi:
                json.dump(data, fi, indent=2)
            logger.info(f" └── [✓] '{self.repo_versions_json}' successfully updated.")

        except OSError as e:
            logger.error(f" └── [!] Failed to write {self.repo_versions_json.name}: {e}")

    def check_repo(self, channel: str, repo: str | None = None) -> dict[str, set[str]]:
        apps = {}

        for package_name, details in self.detailed_package_list.items():
            ch = details['repos'].get(repo)
            if ch in ('latest', 'pre-release') and channel in (ch, 'new'):
                apps.setdefault(ch, set()).add(package_name)

        return apps

    def check_repo_version(self, package: str, version: str | None = None) -> bool:
        entries = self.patched_data.get(package)

        if not isinstance(entries, dict) or not entries:
            return True

        if version is not None:
            entry = entries.get(version)
        else:
            entry = max(entries.values(), key=lambda e: e.get('metadata', {}).get('time_ms', 0))

        if not isinstance(entry, dict):
            return True

        built_repos = entry.get("patch", {}).get('repos', {})
        if not isinstance(built_repos, dict) or not built_repos:
            return True

        def int_ver(v):
            return tuple(int(d) for d in v.split(".")) if v else (0, 0, 0)

        required_repos = self.detailed_package_list[package]['repos']

        for r, chs in built_repos.items():
            if r not in required_repos and isinstance(chs, dict):
                for details in chs.values():
                    if isinstance(details, dict) and details.get('applied', True):
                        return True
                
        for repo, channel in required_repos.items():
            cached_version = self.repo_details.get(repo, {}).get('cached_repos', {}).get(channel, {}).get('version', None)
            patched_version = built_repos.get(repo, {}).get(channel, {}).get('version', None)

            if cached_version and (patched_version is None or int_ver(cached_version) != int_ver(patched_version)):
                return True

        return False
    
#################################
#           OPTIONS             #
#################################

    def options_main(self) -> tuple[dict[str, dict[str, dict[str, str]]], dict[str, set[str]]]:
        repo_options_locations = self.make_options()
        checksums = self.generate_checksum(repo_options_locations)
        self.write_options_checksum_json(checksums)
        self.enabled_patches_per_app, all_enabled_repos = self.filter_repos()

        return self.enabled_patches_per_app, all_enabled_repos
        
    def make_options(self) -> list[Path]:
        repo_options_locations = []

        for repo in self.repo_search:     
            for channel, packages in self.repo_search[repo].items():
                cached_repo = self.get_cached_repo(repo, channel)
                if not cached_repo:
                    continue

                logger.info(f"\n[*] Creating options json(s) from cached repo: '{cached_repo.parent.name}/{cached_repo.name}'")  
                owner = self.repo_details[repo]['owner']

                for package_name in packages:
                    app_options_dir = self.options_dir / package_name
                    app_options_dir.mkdir(parents=True, exist_ok=True)
                    repo_options = app_options_dir / f"{owner}_options_{channel}.json" 

                    result = subprocess.run(
                        [
                            "java",
                            "-jar",
                            str(self.morphe_location),
                            "options-create",
                            "-p",
                            cached_repo,
                            "-o",
                            str(repo_options),
                            "-f",
                            package_name,
                        ],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        check=False,
                    )
                    
                    if result.returncode in (130, 143, -2, -15, -9) or result.returncode < 0:
                        logger.critical("\n └── [!] Options creation cancelled by user.")
                        raise KeyboardInterrupt("Cancelled by user")

                    if result.returncode == 0:
                        logger.info(f" └── [✓] Created options file: '{repo_options.name}' for '{package_name}'.")
                        repo_options_locations.append(repo_options)
                    else:
                        logger.error(f" └── [✗] Failed to create options for '{package_name}' from '{repo}'.")
                        if result.stderr and result.stderr.strip():
                            logger.error(result.stderr.strip())

        return repo_options_locations

    def filter_repos(self) -> tuple[dict[str, dict[str, dict[str, str]]], dict[str, set[str]]]:
        enabled_patches_per_app = {}
        all_enabled_repos = {}

        for app, details in self.detailed_package_list.items():
            app_options_dir = self.options_dir / app
            for repo, channel in details.get('repos', {}).items():
                owner = self.repo_details.get(repo, {}).get('owner')
                options_file_name = app_options_dir / f"{owner}_options_{channel}.json"

                if not options_file_name.is_file():
                    continue

                with open(options_file_name, "r", encoding="utf-8") as f:
                    cached_data = json.load(f)

                    if isinstance(cached_data, list) and cached_data:
                        patches_dict = cached_data[-1].get('patches', {})
                    elif isinstance(cached_data, dict):
                        patches_dict = cached_data.get('patches', {})
                    else:
                        patches_dict = {}

                    for patch, values in patches_dict.items():
                        alias = patch
                        alias_map = self.detailed_package_list[app].get('patch_aliases', {})
                        if patch in alias_map:
                            alias = alias_map[patch]

                        if isinstance(values, dict) and values.get('enabled'):
                            enabled_patches_per_app.setdefault(app, {}).setdefault(alias, {})[repo] = patch
                            all_enabled_repos.setdefault(repo, set()).add(channel)


        return enabled_patches_per_app, all_enabled_repos

    def generate_checksum(self, repo_options_locations: list[Path]) -> dict[str, str]:
        checksums = {}

        for options_path in repo_options_locations:
            try:
                rel_path = options_path.relative_to(self.options_dir).as_posix()
            except ValueError:
                rel_path = str(options_path)

            try:
                with open(options_path, "r", encoding="utf-8") as f:
                    data = json.load(f)

                if isinstance(data, list) and data:
                    patch_data = data[-1].get("patches", {})
                elif isinstance(data, dict):
                    patch_data = data.get("patches", {})
                else:
                    patch_data = {}

                normalised = json.dumps(patch_data, sort_keys=True, separators=(",", ":"))
                checksums[rel_path] = hashlib.sha256(normalised.encode("utf-8")).hexdigest()
            except Exception as e:
                logger.error(f" └── [!] Failed computing checksum for {options_path}: {e}")

        return checksums
        
    def write_options_checksum_json(self, checksums: dict[str, str]) -> None:
        logger.info("\n[*] Updating option checksum cache...")

        existing_checksums = {}

        if self.options_checksum_json.is_file():
            try:
                with open(
                    self.options_checksum_json, "r", encoding="utf-8"
                ) as f:
                    existing_checksums = json.load(f)
            except Exception as e:
                logger.error(f" └── [!] Failed reading checksum cache: {e}")

        existing_checksums.update(checksums)

        self.options_checksum_json.parent.mkdir(parents=True, exist_ok=True)
        with open(self.options_checksum_json, "w", encoding="utf-8") as f:
            json.dump(existing_checksums, f, indent=2, sort_keys=True)

    def merge_target_repos(self, package_name: str, repos: dict[str, str], version_name: str) -> Path:
        if len(repos) == 1:
            logger.debug(f" └── Only one repo ('{next(iter(repos))}') for '{version_name}', package: '{package_name}'")
            repo, channel = next(iter(repos.items()))
            options_to_use = self.options_dir / package_name / f"{self.repo_details[repo]['owner']}_options_{channel}.json"
            return options_to_use

        app_options_dir = self.options_dir / package_name
        output = app_options_dir / f"{package_name}_merge_options_{version_name}.json"
        merged_bundles = []
        seen_shas = set()
        logger.info(f"\n[*] Creating merged options.json for {package_name}...")

        for repo, channel in repos.items():
            logger.info(f" ├── Merging {repo}...")
            owner = self.repo_details[repo]['owner']
            options_file = app_options_dir / f"{owner}_options_{channel}.json"

            with open(options_file, "r", encoding="utf-8") as f:
                data = json.load(f)

            for block in data:
                sha = block.get("meta", {}).get("sha256")
                if sha in seen_shas:
                    logger.info(f"    [!] Skipping duplicate bundle (sha256={sha}) from {owner}")
                    continue
                seen_shas.add(sha)
                merged_bundles.append(block)  # keep meta + patches exactly as generated

        with open(output, "w", encoding="utf-8") as f:
            json.dump(merged_bundles, f, indent=2)

        total_patches = sum(len(b.get("patches", {})) for b in merged_bundles)
        logger.info(f" └── [✓] Merged {len(merged_bundles)} bundles "
            f"({total_patches} patches total) into: {output}")

        return output

    @staticmethod
    def _strip_ansi(text: str) -> str:
        """Remove ANSI color/control sequences from CLI output."""
        return re.sub(r"\x1b\[[0-9;]*m", "", text)

    @staticmethod
    def _split_version_tokens(raw_line: str) -> list[str]:
        """Split a compatible-versions line that may contain multiple versions."""
        cleaned = Morphe._strip_ansi(raw_line).strip()
        if not cleaned:
            return []
        tokens: list[str] = []
        for part in re.split(r"[,;|\t]+", cleaned):
            part = part.strip()
            if part.startswith("[") and part.endswith("]"):
                part = part[1:-1].strip()
            else:
                part = part.lstrip("[").rstrip("]").strip()
            if not part:
                continue
            for sub in re.split(r"\s+(?=(?:[-*•]\s*)?[vV]?\d+\.\d+)", part):
                item = re.sub(r"^(?:[-*•]+)\s*", "", sub).strip()
                if item:
                    tokens.append(item)
        return tokens

    @staticmethod
    def _extract_compatible_versions(section: str) -> list[str]:
        """Extract all compatible version lines listed in a Package name section."""
        versions: list[str] = []
        lines = Morphe._strip_ansi(section).splitlines()
        for idx, line in enumerate(lines):
            match = re.match(r"^\s*Compatible versions?:\s*(.*)$", line, re.IGNORECASE)
            if not match:
                continue
            inline = match.group(1).strip()
            if inline:
                versions.extend(Morphe._split_version_tokens(inline))
            for follow in lines[idx + 1:]:
                stripped = follow.strip()
                if not stripped:
                    if versions:
                        break
                    continue
                if re.match(r"^[A-Za-z][A-Za-z0-9 _-]*:(?:\s|$)", stripped):
                    break
                versions.extend(Morphe._split_version_tokens(stripped))
            break
        return versions

    @staticmethod
    def _normalise_version_str(raw_ver: str) -> str | None:
        """Normalise a compatible version string to its comparable core version."""
        if not raw_ver:
            return None
        cleaned = Morphe._strip_ansi(str(raw_ver)).strip()
        if not cleaned or cleaned.lower() in ("0.0.0", "any", "latest", "any / latest", "none"):
            return None
        ver = re.sub(r"^(?:[><=~!•*]|\s+|-\s+)+", "", cleaned).strip()
        ver = re.sub(r"^[vV]+", "", ver).strip()
        m_core = re.match(r"^(\d+(?:[.-]\d+)*)", ver)
        if m_core:
            clean_ver = m_core.group(1).replace("-", ".").rstrip(".")
        else:
            m_search = re.search(r"(\d+(?:\.\d+)+)", ver)
            clean_ver = m_search.group(1).rstrip(".") if m_search else ""
        if not clean_ver or clean_ver == "0.0.0":
            return None
        digits = [int(d) for d in re.findall(r"\d+", clean_ver)]
        if not digits or all(d == 0 for d in digits):
            return None
        return clean_ver

    @staticmethod
    def _arch_rank(raw_ver: str, target_arch: str) -> int:
        """Rank how well an optional arch suffix in raw_ver matches target_arch."""
        lower = raw_ver.lower()
        norm_target = (target_arch or "").strip().lower().replace("_", "-")
        has_arm64 = any(tok in lower for tok in ("arm64-v8a", "arm64_v8a", "arm64", "aarch64", "armv8"))
        has_armv7 = any(tok in lower for tok in ("armeabi-v7a", "armeabi_v7a", "armeabi", "armv7a", "armv7", "arm-v7a"))
        has_x86_64 = "x86_64" in lower or "x86-64" in lower
        has_x86 = (not has_x86_64) and bool(re.search(r"(?:^|[\W_])x86(?:$|[\W_])", lower))
        has_universal = any(tok in lower for tok in ("allabis", "universal", "noarch"))

        if not any((has_arm64, has_armv7, has_x86_64, has_x86, has_universal)):
            return 2
        if has_universal or norm_target in ("all", "universal", "noarch", ""):
            return 2
        if norm_target in ("arm64-v8a", "arm64", "aarch64", "armv8", "armv8a"):
            return 3 if has_arm64 else (1 if has_armv7 else 0)
        if norm_target in ("armeabi-v7a", "armv7", "armv7a", "arm-v7a", "armeabi"):
            return 3 if has_armv7 else 0
        if norm_target in ("x86-64", "x86_64"):
            return 3 if has_x86_64 else (1 if has_x86 else 0)
        if norm_target == "x86":
            return 3 if has_x86 else 0
        return 2

    def _parse_compatible_versions(self, raw_versions: list[str]) -> list[tuple[tuple[int, ...], str | None]]:
        """Parse, rank (arch-compatible, newest, stable first), and deduplicate version strings."""
        candidates: list[tuple[tuple[int, tuple[int, ...], int, int], tuple[int, ...], str]] = []
        for raw_ver in raw_versions:
            clean_ver = self._normalise_version_str(raw_ver)
            if not clean_ver:
                continue
            tup_ver = tuple(int(d) for d in re.findall(r"\d+", clean_ver))
            is_prerelease = bool(
                re.search(
                    r"(?:^|[\W_])(?:beta|alpha|rc|preview|dev|canary|nightly)(?:\d*|[\W_]|$)",
                    raw_ver,
                    re.IGNORECASE,
                )
            )
            stability_rank = 0 if is_prerelease else 1
            arch_rank = self._arch_rank(raw_ver, self.arch)
            arch_compat = 1 if arch_rank > 0 else 0
            sort_key = (arch_compat, tup_ver, stability_rank, arch_rank)
            candidates.append((sort_key, tup_ver, clean_ver))

        if not candidates:
            return [((0, 0, 0), None)]

        candidates.sort(key=lambda item: item[0], reverse=True)
        deduped: list[tuple[tuple[int, ...], str | None]] = []
        seen: set[str] = set()
        for _, tup_ver, clean_ver in candidates:
            if clean_ver not in seen:
                seen.add(clean_ver)
                deduped.append((tup_ver, clean_ver))
        return deduped

    @staticmethod
    def _iter_patch_versions(patch_info: tuple) -> list[tuple[tuple[int, ...], str | None]]:
        """Return all (version_tuple, version_str) pairs supported by a patch entry."""
        if len(patch_info) >= 4 and patch_info[3]:
            return list(patch_info[3])
        return [(patch_info[1], patch_info[2])]

    def _patch_supports_version(self, patch_info: tuple, target_version: str) -> bool:
        """Return True if patch_info explicitly lists target_version as compatible."""
        norm_target = self._normalise_version_str(target_version) or target_version
        for _, ver_str in self._iter_patch_versions(patch_info):
            if ver_str and (ver_str == target_version or ver_str == norm_target):
                return True
        return False

    @staticmethod
    def _patch_is_universal(patch_info: tuple) -> bool:
        """Return True if patch_info has no specific version constraint."""
        for tup_ver, ver_str in Morphe._iter_patch_versions(patch_info):
            if not ver_str or str(ver_str).strip().lower() in ("0.0.0", "any", "latest", "any / latest", "none") or tup_ver == (0, 0, 0):
                return True
        return False

    def check_aliase_clash(self, package_name: str, target_version: str, enabled_patches_per_app_versions: dict, options_to_use: Path) -> None:
        with open(options_to_use, "r", encoding="utf-8") as f:
            data = json.load(f)

        entries = [data] if isinstance(data, dict) else (data if isinstance(data, list) else [])
        
        for alias, details in enabled_patches_per_app_versions.items():
            if len(details) > 1:
                logger.info(f" └── [!] Alias found {alias}")
                for repo, patch_info in details.items():
                    channel = self.detailed_package_list[package_name]['repos'][repo]
                    shas = self.get_sha(repo, package_name, channel)
                    patch_name = patch_info['patch_name']
                    supported_versions = patch_info.get('versions', {})

                    for entry in entries:
                        if not isinstance(entry, dict):
                            continue
                        sha = entry.get('meta', {}).get('sha256')

                        if not sha or sha not in shas:
                            continue

                        patches = entry.get('patches', {})
                        if isinstance(patches, dict) and patch_name in patches:
                            is_enabled = patches[patch_name].get('enabled', False)

                            if target_version not in supported_versions and is_enabled:
                                logger.info(f"       └── [!] Disabling {patch_name} in {repo} as version does not match target.")
                                patches[patch_name]['enabled'] = False

                            elif target_version in supported_versions and not is_enabled:
                                logger.info(f"       └── [!] Enabling {patch_name} in {repo} as version matches target.")
                                patches[patch_name]['enabled'] = True

        with open(options_to_use, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def get_sha(self, repo: str, package_name: str, channel: str) -> set[str]:
        shas = set()
        owner = self.repo_details[repo]['owner']
        options_file = self.options_dir / package_name / f"{owner}_options_{channel}.json"

        with open(options_file, "r", encoding="utf-8") as f:
            data = json.load(f)

        for entry in data:
            if isinstance(entry, dict):
                sha = entry.get('meta', {}).get('sha256')
                if sha:
                    shas.add(sha)

        return shas

#################################
#      GET PATCH VERSIONS       #
#################################

    def get_patch_versions_main(self, enabled_patches_per_app: dict[str, dict[str, dict[str, str]]], enabled_repos: dict[str, set[str]]) -> tuple[dict[str, dict[str, dict]], dict[str, dict[str, dict[str, dict]]]]:
        enabled_patches_per_app_versions = self.get_patch_versions(enabled_repos, enabled_patches_per_app)
        logger.debug(f"enabled_patches_per_app_versions:\n{enabled_patches_per_app_versions}")
        package_req = self.find_package_req(enabled_patches_per_app_versions)
        return package_req, enabled_patches_per_app_versions

    def get_patch_versions(self, enabled_repos: dict[str, set[str]], enabled_patches_per_app: dict[str, dict[str, dict[str, str]]]) -> dict[str, dict[str, dict[str, dict]]]:
        logger.info(f"\n[*] Searching for patches in {len(enabled_repos)} repos:")
        enabled_patches_per_app_versions = {}

        for repo, channels in enabled_repos.items():
            logger.info(f" ├── {repo}")

            for repo_channel in channels:

                cached_repo = self.get_cached_repo(repo, repo_channel)

                if not cached_repo:
                    continue

                result = subprocess.run(
                    [
                        "java",
                        "-jar",
                        str(self.morphe_location),
                        "list-patches",
                        "--patches",
                        cached_repo,
                        "--with-packages",
                        "--with-versions",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )

                if result.returncode in (130, 143, -2, -15, -9) or result.returncode < 0:
                    logger.critical("\n │     └── [!] Patch listing cancelled by user.")
                    raise KeyboardInterrupt("Cancelled by user")

                if result.returncode == 0:
                    logger.info(f" │     └── [✓] Channel: {repo_channel} - Success!")
                    clean_stdout = self._strip_ansi(result.stdout)
                    for block in clean_stdout.split('Index: ')[1:]:
                        patch_search = re.search(r"Name:\s*(.+)", block)
                        if not patch_search:
                            continue

                        patch_name = patch_search.group(1).strip()
                        package_sections = re.split(r"^\s*Package(?:\s+name)?:\s*", block, flags=re.IGNORECASE | re.MULTILINE)[1:]

                        if package_sections:
                            for section in package_sections:
                                pkg_tokens = section.split()
                                if not pkg_tokens:
                                    continue
                                pkg = pkg_tokens[0].strip().rstrip(",;:")

                                if pkg in enabled_patches_per_app:
                                    versions = self._extract_compatible_versions(section)
                                    vc_search = re.search(r"^([ \t]*)Version codes:[ \t]*\r?\n((?:\1[ \t]+[^\r\n]+\r?(?:\n|$))+)", section, re.MULTILINE)
                                    vc_block = vc_search.group(2) if vc_search else ""

                                    for version in (versions or ["0.0.0"]):
                                        version_digits = re.findall(r"\d+", version)
                                        tup_ver = tuple(int(d) for d in version_digits) if version_digits else (0, 0, 0)
                                        ver_str = version.strip()

                                        abi_version_codes = {}
                                        vcs = (re.search(rf"^[ \t]*{re.escape(ver_str)}:[ \t]*(.+)$", vc_block, re.MULTILINE) if vc_block else re.search(r"Version codes:[ \t]+([A-Z0-9_]+=\d+.*)", section))

                                        if vcs:
                                            version_codes = vcs.group(1).strip()
                                            abi_codes = re.findall(r"([A-Z0-9_]+)=(\d+)", version_codes)
                                            normalised_abis = {'ARM64_V8A': 'arm64-v8a', 'ARMEABI_V7A': 'armeabi-v7a', 'X86_64': 'x86_64', 'X86': 'x86'}
                                            abi_version_codes = {normalised_abis.get(abi, abi.lower()): int(vc) for abi, vc in abi_codes}

                                        repo_pkg_channel = self.detailed_package_list[pkg]['repos'].get(repo)

                                        if repo_pkg_channel != repo_channel:
                                            continue

                                        for alias, details in enabled_patches_per_app[pkg].items():

                                            if repo in details and details[repo] == patch_name:

                                                repo_entry = (enabled_patches_per_app_versions.setdefault(pkg, {}).setdefault(alias, {}).setdefault(repo, {
                                                        'patch_name': patch_name,
                                                        'channel': repo_pkg_channel,
                                                        'versions': {},
                                                    })
                                                )

                                                repo_entry['versions'][ver_str] = {
                                                    'version_name_tuple': tup_ver,
                                                    'abi_version_codes': abi_version_codes,
                                                    'universal': False
                                                }

                        else:
                            for app_pkg, aliases in enabled_patches_per_app.items():
                                for alias, details in aliases.items():
                                    if repo in details and details[repo] == patch_name:
                                        enabled_patches_per_app_versions.setdefault(app_pkg, {}).setdefault(alias, {})[repo] = {
                                            'patch_name': patch_name,
                                            'channel': repo_channel,
                                            'versions': {
                                                '0.0.0': {
                                                    'version_name_tuple': (0, 0, 0),
                                                    'abi_version_codes': {},
                                                    'universal': True
                                                }
                                            }
                                        }

                else:
                    err_msg = result.stderr.strip().splitlines()[-1] if result.stderr else "Unknown error"
                    logger.error(f" │     └── [✗] Repo search failed (exit code {result.returncode}): {err_msg}")

        return enabled_patches_per_app_versions

    def find_package_req(self, enabled_patches_per_app_versions: dict[str, dict[str, dict[str, dict]]]) -> dict[str, dict[str, dict]]:
        output = {}

        for package_name, aliases  in enabled_patches_per_app_versions.items():
            package_req_tup = {}
            for aliase_details in aliases.values():
                for repo_details in aliase_details.values():
                    for str_ver, details in repo_details['versions'].items():
                        abi_version_codes = details.get('abi_version_codes')

                        if str_ver not in package_req_tup:
                            package_req_tup[str_ver] = {'tup_ver': details.get('version_name_tuple'), 
                                                        'abi_version_codes': dict(abi_version_codes) if abi_version_codes else {},
                                                        'universal': details.get('universal')}

                        else:
                            if not details.get('universal', False):
                                package_req_tup[str_ver]['universal'] = False
                            if abi_version_codes:
                                if not package_req_tup[str_ver].get('abi_version_codes'):
                                    package_req_tup[str_ver]['abi_version_codes'] = dict(abi_version_codes)
                                else:
                                    for abi, code in abi_version_codes.items():
                                        package_req_tup[str_ver]['abi_version_codes'].setdefault(abi, code)

            def _ver_rank(item: tuple[str, dict]) -> tuple[bool, tuple[int, ...], int]:
                ver_str, info = item
                is_pre = bool(
                    re.search(
                        r"(?:^|[\W_])(?:beta|alpha|rc|preview|dev|canary|nightly)(?:\d*|[\W_]|$)",
                        str(ver_str),
                        re.IGNORECASE,
                    )
                )
                return (ver_str == '0.0.0', info['tup_ver'] or (0, 0, 0), 0 if is_pre else 1)

            sorted_versions = dict(sorted(package_req_tup.items(), key=_ver_rank, reverse=True))
            output[package_name] = sorted_versions
        
        return output

#################################
#            PATCH              #
#################################

    def check_options_to_use(self, package_name: str, target_version: str, latest: bool, enabled_patches_per_app_versions: dict, run: int) -> tuple[dict[str, str], Path]:
        if run == 1:
            repos = self.check_repo_reqs(enabled_patches_per_app_versions[package_name], target_version)
            options_to_use = self.merge_target_repos(package_name, repos, target_version)
            self.check_aliase_clash(package_name, target_version, enabled_patches_per_app_versions[package_name], options_to_use)
            logger.debug("run == 1")

        else:
            version_digits = re.findall(r"\d+", target_version)
            target_tuple = tuple(int(d) for d in version_digits) if version_digits else (0, 0, 0)
            repo_per_version = self.check_repo_per_version(enabled_patches_per_app_versions[package_name])
            logger.debug(f"Check options to use, repo per version: {repo_per_version}")
            
            repos = repo_per_version.get((0, 0, 0), {}) if latest else {**repo_per_version.get((0, 0, 0), {}), **repo_per_version.get(target_tuple, {})}

            options_to_use = self.merge_target_repos(package_name, repos, target_version)
            self.check_aliase_clash(package_name, target_version, enabled_patches_per_app_versions[package_name], options_to_use)
            logger.debug("run == 2")

        if len(repos) == 0:
            logger.error(f" └── [✗] No repos found for target version: {target_version}")
            raise ValueError(f"No repos found for target version: {target_version}")

        logger.debug(f"Check options to use: repo_versions/repos:\n{target_version} {repos}")

        return repos, options_to_use

    def check_repo_reqs(self, aliase_details: dict[str, dict[str, dict]], target_version: str) -> dict[str, str]:
        repos = {}
        for alias, repo_details in aliase_details.items():
            for repo, details in repo_details.items():
                if target_version in details.get('versions', {}):
                    repos.setdefault(repo, details.get('channel', ""))
                    break
            else:
                if repo_details:
                    best_candidate = max(repo_details.items(), key=lambda item: max((v['version_name_tuple'] for v in item[1].get('versions', {}).values()), default=(0, 0, 0)))
                    chosen_repo = best_candidate[0]
                    if chosen_repo:
                        repos.setdefault(chosen_repo, best_candidate[1].get('channel', ""))
                else:
                    logger.error(f" └── [!] No repo found for alias: {alias}")
        return repos
    
    def check_repo_per_version(self, aliase_details: dict[str, dict[str, dict]]) -> dict[tuple[int, ...], dict[str, str]]:
        output = {}

        for repo_details in aliase_details.values():
            for repo, val in repo_details.items():
                for ver_info in val.get('versions', {}).values():
                    output.setdefault(ver_info.get('version_name_tuple', (0, 0, 0)), {})[repo] = val['channel']

        return output 

    def patch(self, package_name: str, version_name: str, repos: dict[str, str], options_to_use: Path, striplibs: bool, strat: int, arch: str, output: Path, original_dir: Path | None = None) -> tuple[bool, Path | str | None, Path | str | None, dict | None]:
        dest = None

        if not version_name or str(version_name).strip().lower() in ("0.0.0", "none", "any", "latest", "any / latest"):
            logger.error(f" └── [!] Invalid version '{version_name}' for patching {package_name}. Never fallback to 0.0.0.")
            return False, dest, f"Invalid version '{version_name}'", None

        cmd = ["java"]

        if self.low_spec_mode:
            tmp_dir = self.project_root / "tmp"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            cmd += ["-Xms128m", "-Xmx1536m", f"-Djava.io.tmpdir={tmp_dir}"]

        cmd += ["-jar", str(self.morphe_location), "patch"]

        if not repos:
            logger.error(" └── [!] Repo list is empty.")
            return False, dest, "Repo list is empty.", None

        if len(repos) == 1:
            dest = "one_repo" 

        for repo, channel in repos.items():
            owner = self.repo_details[repo]['owner']
            repo_name = self.repo_details[repo]['repo_name']
            mpp_path = self.get_cached_repo(repo, channel)
            if not mpp_path:
                raise FileNotFoundError(f"No cached .mpp bundle found for {owner}/{repo_name} on channel '{channel}'")

            cmd += ["--patches", str(mpp_path)]

        if striplibs and arch not in ("all", "universal"):
            cmd += ["--striplibs", arch]

        output.parent.mkdir(parents=True, exist_ok=True)
        result_dest = output.parent / "result.json"
        version_dir = original_dir if original_dir is not None else (self.original_dir / package_name / version_name)
        version_dir_name = version_dir.name
        candidate_names = (
            f"{package_name}.xapk",
            f"{package_name}.apkm",
            f"{package_name}.apks",
            f"{package_name}.apk",
            f"{package_name}-{version_dir_name}.xapk",
            f"{package_name}-{version_dir_name}.apkm",
            f"{package_name}-{version_dir_name}.apks",
            f"{package_name}-{version_dir_name}.apk",
        )
        input_package = next((version_dir / name for name in candidate_names if (version_dir / name).is_file()), None)

        if input_package is None:
            logger.error(f"No apk or xapk found for {package_name}, version: {version_name}")
            return False, dest, f"No APK or XAPK found for {package_name} v{version_name}", None

        cmd += ["--result-file", str(result_dest), "--options-file", str(options_to_use)]

        if strat == 1:
            cmd += ["--force"]

        cmd += ["--out", str(output), str(input_package)]

        try:
            logger.info(f"[*] Attempting to patch package: {package_name}, version: {version_name}...")
            logger.debug(f"Patch command:\n{cmd}\n")
            subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)

            if output.is_file():
                now = datetime.now()
                timestamp = now.strftime("%Y-%m-%d %H:%M:%S")
                time_ms = int(now.timestamp() * 1000)
                logger.info(f" └── [✓] Successfully patched {package_name} v{version_name}")
                return True, output, result_dest, {'time': timestamp, 'time_ms': time_ms}
            else:
                logger.error(" └── [!] Java exited with code 0, but output APK was not found.")
                return False, dest, "Java exited with code 0, but output APK was not found.", None

        except subprocess.CalledProcessError as e:
            if e.returncode in (130, 143, -2, -15, -9) or e.returncode < 0:
                logger.critical("\n └── [!] Patch process cancelled by user.")
                raise KeyboardInterrupt("Patching interrupted by user")

            stderr_raw = e.stderr.strip() if e.stderr else ""
            stdout_raw = e.stdout.strip() if e.stdout else ""
            error_msg = next((line.strip() for line in stderr_raw.splitlines() if line.strip()), "Unknown CLI error")

            logger.error(f" └── [!] Morphe CLI failed (exit code {e.returncode}): {error_msg}")
            if stderr_raw and "NoClassDefFoundError" in stderr_raw and "java/net/http/HttpClient" in stderr_raw:
                logger.error(" └── [!] Active Java runtime is missing the 'java.net.http' module. Rebuild the container image or install a full Java 21+ JRE/JDK.")
            if stderr_raw and stderr_raw != error_msg:
                logger.debug(f"Morphe CLI stderr:\n{stderr_raw}")
            if stdout_raw:
                logger.debug(f"Morphe CLI stdout:\n{stdout_raw}")

            full_reason = f"Morphe CLI failed (exit code {e.returncode}): {error_msg}\n{stderr_raw}" if (stderr_raw and stderr_raw != error_msg) else f"Morphe CLI failed (exit code {e.returncode}): {error_msg}"
            return False, dest, full_reason, None

        except FileNotFoundError:
            logger.error(" └── [!] Java executable not found. Ensure Java is installed and on your PATH.")
            return False, dest, "Java executable not found.", None

        except KeyboardInterrupt:
            logger.critical("\n └── [!] Patch process cancelled by user.")
            raise