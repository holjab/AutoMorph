[🏠 Documentation Hub](README.md) › **User Guide & Configuration**

---

# AutoMorph User Guide & Configuration

Welcome to the AutoMorph user guide! This document explains how to use the web interface to configure packages, customize patch options, manage build schedules, and download patched APKs.

---

## Table of Contents

- [1. Web Interface Overview](#1-web-interface-overview)
- [2. Adding & Managing Packages](#2-adding--managing-packages)
  - [2.1 Add Package Wizard](#21-add-package-wizard)
  - [2.2 Choosing Patch Repositories & Pre-Release Channels](#22-choosing-patch-repositories--pre-release-channels)
  - [2.3 Target Architecture (Per-App or Global)](#23-target-architecture-per-app-or-global)
  - [2.4 Enabling and Disabling Apps](#24-enabling-and-disabling-apps)
  - [2.5 Manual Base Package Upload & Custom Patch Runs](#25-manual-base-package-upload--custom-patch-runs)
  - [2.6 Removing Apps & Cleaning Up Artifacts](#26-removing-apps--cleaning-up-artifacts)
  - [2.7 How AutoMorph Fetches APKs (Download Source Priority)](#27-how-automorph-fetches-apks-download-source-priority)
  - [2.8 Custom App Sources & Layered Configuration (`custom_sources.yaml`)](#28-custom-app-sources--layered-configuration-custom_sourcesyaml)
- [3. Customizing Patch Options & Patch Aliases](#3-customizing-patch-options--patch-aliases)
  - [3.1 Patch Selection & Options](#31-patch-selection--options)
  - [3.2 Patch Aliases (Cross-Repository Patch Mapping)](#32-patch-aliases-cross-repository-patch-mapping)
- [4. Triggering Builds & Patching Strategies](#4-triggering-builds--patching-strategies)
  - [4.1 Manual Single, Custom, or Batch Builds](#41-manual-single-custom-or-batch-builds)
  - [4.2 Scheduled Automated Builds](#42-scheduled-automated-builds)
  - [4.3 Patching Strategies & Repo-Triggered Rebuilds](#43-patching-strategies--repo-triggered-rebuilds)
- [5. System & Performance Settings](#5-system--performance-settings)
  - [5.1 Target Architecture](#51-target-architecture)
  - [5.2 Strip Native Libraries](#52-strip-native-libraries)
  - [5.3 Low-Spec Mode (Recommended for Free Tier)](#53-low-spec-mode-recommended-for-free-tier)
  - [5.4 Run on Startup](#54-run-on-startup)
  - [5.5 Repository Ingress & Base URL (Optional)](#55-repository-ingress--base-url-optional)
  - [5.6 Timezone & Schedule Time](#56-timezone--schedule-time)
  - [5.7 Retention & Storage Cleanup](#57-retention--storage-cleanup)
- [6. Custom Keystore & Seamless Updates (Morphe App Compatibility)](#6-custom-keystore--seamless-updates-morphe-app-compatibility)
  - [6.1 Why Keystores Matter for Updates](#61-why-keystores-matter-for-updates)
  - [6.2 Exporting and Placing Your Keystore](#62-exporting-and-placing-your-keystore)
- [7. Email Dispatcher & Build Reports](#7-email-dispatcher--build-reports)
- [8. Downloading & Browsing Builds](#8-downloading--browsing-builds)
- [9. (Optional) Obtainium & F-Droid Sync](#9-optional-obtainium--f-droid-sync)
  - [9.1 How It Works](#91-how-it-works)
  - [9.2 1-Tap Import via Obtainium (QR Code & Deep Link)](#92-1-tap-import-via-obtainium-qr-code--deep-link)
  - [9.3 Adding AutoMorph as an F-Droid Repository (Obtainium & Neo Store)](#93-adding-automorph-as-an-f-droid-repository-obtainium--neo-store)
  - [9.4 Seamless In-Place App Updates](#94-seamless-in-place-app-updates)

---

## 1. Web Interface Overview

Once you navigate to your AutoMorph portal (via your [configured tunnel](tunnels.md) or local address), the dashboard provides:
* **Top Navigation & Controls**: Status badge, **Run Now**, **Obtainium** sync, **Add Package**, Dark/Light theme toggle, and a **Live Console** button when a build is active.
* **System Status & Stats**: Next scheduled run, **Last Pipeline Run** (click the card when idle to open the **Last Pipeline Run Summary** modal with **Run Summary**, **Console Log**, **HTML Report**, and **Copy Debug Log**, or the live console while a run is active), patched APK storage usage, and configured apps/upstream repos counts.
* **Four Main Tabs**:
  * **Configured Apps**: Searchable/filterable app cards (`All Apps`, `Active Next Run`, `Disabled`) with patch status, download links, and per-app actions.
  * **Patch Repos**: Manage global patch repositories, inspect cached vs. upstream GitHub/GitLab versions (stable and pre-release), and download updates with 1 click.
  * **Settings & Tunnels**: System/build flags, retention limits, repository ingress URL, and email dispatcher configuration.
  * **Browse APKs**: Built-in file explorer for `apps/patched/` with a **Patch Result Audit** viewer for `result.json` and file/folder deletion.
* **Footer Version & Update Check**: Click the version tag in the footer to compare your running build against the latest published release.

---

## 2. Adding & Managing Packages

### 2.1 Add Package Wizard
Click **Add Package** in the top navigation bar to launch the 5-step wizard:
1. **Select Package**: Search the cached Morphe community catalog (or click **Custom Package** to enter any Android package ID for universal patches).
2. **Suggested Repos**: Choose the package's **Architecture** (defaults to the global setting) and select from recommended, global, or custom GitHub/GitLab patch repositories, with per-repo **Pre-release** toggles.
3. **Configure Patches**: Click **See Available Patches** to load patches from the selected bundles, filter by repo/scope/status, toggle patches, and edit patch option values.
4. **Rules & Aliases**: *(Optional)* Define [patch aliases](#32-patch-aliases-cross-repository-patch-mapping) across multiple repositories.
5. **Review & Save**: Preview the generated `config.yaml` block and click **Save to config.yaml**.

### 2.2 Choosing Patch Repositories & Pre-Release Channels
AutoMorph supports both global repositories (under the **Patch Repos** tab) and per-package repository overrides:
* **Per-Repo Pre-Release Channels**: Each repository attached to an app has its own **Pre-release** checkbox (stored per repo in `config.yaml`), allowing you to track `pre-release` builds from one repository while keeping another on `latest` (stable).
* **Patch Repos Tab**: View cached on-disk `.mpp` bundle versions side-by-side with live upstream GitHub/GitLab **Stable** and **Pre-release** releases. Click **Check Updates** to query upstream releases, **Update** on an individual channel row, or **Update All Repos** to download all available updates.
* > [!TIP]
  > If you track many repositories and hit GitHub's anonymous rate limit (60 requests/hour), set `GITHUB_TOKEN` in `.env`.

### 2.3 Target Architecture (Per-App or Global)
Each app can target a specific architecture (`arm64-v8a`, `armeabi-v7a`, `x86_64`, `x86`, or `all`):
* **Default**: Follows the global architecture configured in the **Settings & Tunnels** tab.
* **Per-App Customization**: You can change it anytime in the **Add Package Wizard** (Step 2) or by clicking **Configure App & Patches** (tune icon) on the app card.

### 2.4 Enabling and Disabling Apps
Each app card features a toggle switch:
* **Enabled (ON)**: Included in daily scheduled patching checks.
* **Disabled (OFF)**: Kept in your configuration (commented in `config.yaml`) and skipped during automated batch runs.

### 2.5 Manual Base Package Upload & Custom Patch Runs
If automatic download sources fail for a specific app, or if you want to patch a specific cached/local APK:
* **Upload Base Package**: Open the card's **More actions (`⋮`)** menu and click **Upload Base Package**.
  * Accepts `.apk`, `.xapk`, `.apkm`, and `.apks` files (uploaded in 5 MB chunks).
  * Displays suggested versions filtered by your configured patch repository, inspects package metadata client-side and server-side, places the file under `apps/original/<package>/<version>/`, and can optionally start patching immediately.
* **Custom Patch Run**: Click the dropdown arrow (`▾`) next to **Patch Now** on an app card to open **Custom Patch Run**:
  * **Target Version**: Leave blank for automatic resolution from your patch repository, or pick/enter a specific version.
  * **Local files only (don't download)**: Restricts the run to existing files in `apps/original/` (fails instead of downloading if not found).

### 2.6 Removing Apps & Cleaning Up Artifacts
Open the card's **More actions (`⋮`)** menu and click **Remove App** to open the selective cleanup modal. You can choose individually whether to delete:
* **App Configuration & Run History** (`config.yaml` entry and per-app run state)
* **Patched APKs & Repository Feed** (`apps/patched/<package>/`, `patched.json` entry, and rebuilds Obtainium/F-Droid feeds)
* **Original / Base APKs** (`apps/original/<package>/`)
* **Saved Patch Options** (`tools/automorph-data/options/<package>/`)

Shared patch bundles, the Morphe catalog, and `config.yaml.bak` are never deleted.

### 2.7 How AutoMorph Fetches APKs (Download Source Priority)
When AutoMorph needs to download an original base APK to patch, it attempts to acquire it through a strict priority order:

```mermaid
flowchart LR
    A[Package Download Request] --> B[1. Known / Custom Sources<br/>HTML & GitHub Releases]
    B -->|Found| S[Download APK]
    B -->|Not Configured / Failed| C[2. Google Play<br/>Direct Retail via goopdl]
    C -->|Success| S
    C -->|Unavailable / Failed| D[3. Fallback Scrapers<br/>Uptodown → APKCombo → APKPure → Aptoide]
    D -->|Success| S
    D -->|All Failed| F[Build Failure Logged]
```

1. **Known / Custom Sources (`html` / `github`)**:
   - Curated direct developer sources, such as Tasker's official release server or GitHub Releases (e.g. Infinity).
   - If an app is configured in known sources, AutoMorph **always prioritizes this first**.
2. **Google Play (`gplay`)**:
   - Direct downloads of official Google Play retail builds via `goopdl`.
   - Used as the primary source for standard Play Store apps whenever a custom source is not specified.
   - **Authentication**: If you provide `GOOPDL_ACCOUNT_EMAIL` and `GOOPDL_AAS_TOKEN` in your `.env` file, AutoMorph authenticates directly through your account. If omitted, it automatically falls back to anonymous session tokens (Aurora Store token dispenser).
   - > [!NOTE]
   - > **Oracle Cloud & VPS Caveat**: Anonymous Aurora Store dispenser tokens frequently get blocked or rate-limited on cloud datacenter IP ranges (especially Oracle Cloud servers). If you host AutoMorph on an Oracle VPS or experience Google Play download timeouts, configure a dedicated, disposable Google account with an AAS token in `.env` (never use your personal account). See the [Installation & `.env` Guide](installation.md#step-2-configure-env) for instructions.
3. **Fallback Public Scrapers (In Order: Uptodown → APKCombo → APKPure → Aptoide)**:
   - If Google Play fails, or if an app is paid, region-restricted, or requires an older version, AutoMorph sequentially probes public mirrors in priority order to find a verified version code and download link matching your target architecture.

### 2.8 Custom App Sources & Layered Configuration (`custom_sources.yaml`)
AutoMorph uses a **2-tier layered configuration** for known download sources:

* **Built-in Defaults (`defaults/app_sources.yaml`)**:
  Shipped directly inside the AutoMorph image and repository. These contain verified community sources (like Tasker and Infinity) and update automatically whenever you update AutoMorph (`docker compose pull`).
* **User Customizations (`tools/automorph-data/custom_sources.yaml` or `app_sources.yaml`)**:
  Located in your host-mounted volume. You can add private GitHub releases, direct web directory downloads, or override built-in settings.

#### How Layering Works:
AutoMorph loads the built-in defaults first, then layers your custom file on top in memory at runtime:
* **Zero Maintenance**: You never need to manually copy or sync upstream source updates into your host volume.
* **Full Overrides**: Any package key you define in your host file takes precedence over the built-in default.

#### Configuration Examples:
To add your own custom app source, create or edit `tools/automorph-data/custom_sources.yaml` (or `app_sources.yaml`):

```yaml
# Example 1: Direct HTML Directory (like Tasker)
net.dinglisch.android.taskerm:
  type: html
  target_url: https://tasker.joaoapps.com/releases/playstore/
  asset_pattern: '^Tasker\.(?P<version>\d+(\.\d+)+[a-zA-Z0-9_-]*)\.apk$'

# Example 2: GitHub Releases (like Infinity)
ml.docilealligator.infinityforreddit.plus:
  type: github
  repo: Docile-Alligator/Infinity-For-Reddit
  asset_pattern: '^Infinity\+-v.*\.apk$'

# Example 3: Private or Custom Repository
com.example.mycustomapp:
  type: github
  repo: myusername/my-custom-app
  asset_pattern: '.*-arm64-v8a\.apk$'
```

> [!TIP]
> **Contributing Sources Upstream**: If you have created a working source definition for a popular app and would like to contribute it to the project so that all AutoMorph users can benefit from it out-of-the-box, please open an issue on GitHub! If appropriate, we'll review it and merge it into the built-in default list.

---

## 3. Customizing Patch Options & Patch Aliases

For any package, click **Configure App & Patches** (the tune icon on the app card) to open the configuration modal, then switch between the **Patch Repositories**, **Patches & Options**, and **Patch Aliases** tabs.

### 3.1 Patch Selection & Options
* **Explore Patches**: View all available patches provided by your configured repositories.
* **Toggle Patches**: Switch individual patches ON or OFF (e.g., enable custom branding, remove ads, or disable debugging).
* **Configure Values**: Edit patch option values where supported (e.g., custom package names, user-agent overrides).
* **Save Changes**: Click **Save Options** to persist your selections.

### 3.2 Patch Aliases (Cross-Repository Patch Mapping)
When you enable patches from two or more repositories (for instance, the official Morphe patches and community or ReVanced repositories), different repositories often contain patches that perform the exact same role under different names (e.g., `Unlock Premium` vs. `Enable Premium`, or `Hide Ads` vs. `Ad-blocker`).

Without patch aliases, having both patches enabled could cause collisions or patch failures when switching between versions.

#### How Patch Aliases Work:
1. **Define an Alias Name**: Create a new alias and give it any name you like (e.g., `Unlock Premium`). *The only restriction is that the alias name must not match the exact name of another already enabled patch.*
2. **Assign Patches per Repository**: Use the dropdown menus for each configured repository to select which patch fulfills that alias role in that specific repository.
3. **Dynamic Version-Aware Selection**: During build time, AutoMorph inspects the package version currently being targeted:
   * If a repository's aliased patch is not compatible with the target version, AutoMorph automatically disables it in that repository's options.
   * If a repository's aliased patch matches the target version, AutoMorph automatically enables it.

> [!TIP]
> Patch aliases prevent conflicts when combining multiple repositories and ensure that AutoMorph always picks the right patch for the specific version being patched without any manual intervention.

---

## 4. Triggering Builds & Patching Strategies

### 4.1 Manual Single, Custom, or Batch Builds
* **Single App**: Click **Patch Now** on an individual app card to force-patch that package immediately, or click the split-button arrow (`▾`) to run with a custom **Target Version** and/or **Local files only** mode.
* **Run All**: Click **Run Now** in the top navigation bar to run through all enabled packages.
* **Live Console & Stop**: During patching, the **Pipeline Execution Console** streams progress in real time and includes a **Stop** button to cancel an active run.

### 4.2 Scheduled Automated Builds
AutoMorph includes an internal daily scheduler. It runs automatically once every 24 hours at the time configured in your system settings (and can optionally trigger an initial run on container startup).

### 4.3 Patching Strategies & Repo-Triggered Rebuilds
When AutoMorph begins patching a package, it checks whether a new app version is available **or** whether any configured patch repository bundle (`.mpp`) has changed in version/hash since the last build recorded in `patched.json` — so updated patches automatically trigger a rebuild even if the app version is unchanged.

It then collects the supported package versions across all enabled patches (sorted highest to lowest) and runs through an automated two-stage patching pipeline:

```mermaid
graph TD
    A[Start Patching Package] --> B[Collect Compatible Versions]
    B --> C[Strategy 1: All Enabled Patches on Highest Version]
    C -->|Patch Succeeded?| D{Yes / No}
    D -->|Yes| E[Build Successful! Save APK]
    D -->|No| F{More Versions?}
    F -->|Yes| C
    F -->|No| H[Strategy 2: Version-Compatible Patches Only]
    H -->|Try Top-Down| I{Patch Succeeded?}
    I -->|Yes| E
    I -->|No| L[Build Failed: Log Errors]
```

#### Strategy 1: All Enabled Patches (Force Mode)
* **How it works**: AutoMorph attempts to apply **all enabled patches** to the highest listed supported package version (running Morphe CLI with `--force`).
* **Fallback**: If patching fails, AutoMorph moves down the version list, attempting the next lower supported version with all enabled patches.
* **Goal**: Maximizes feature coverage on the newest compatible version possible.

#### Strategy 2: Version-Specific Patches Only (Strict Compatibility Mode)
* **When it activates**: If all supported versions fail under Strategy 1 (except when only 1 repository and 1 target version exist, in which case Strategy 2 would be identical and is skipped).
* **How it works**: AutoMorph resets back to the top of the version list, but this time **only enables patches that are explicitly declared compatible with that exact version** (plus universal patches with no version restrictions). Any patch not certified for that version is excluded.
* AutoMorph works down the version list under Strategy 2 until it finds a combination that builds cleanly.
* **Goal**: Guarantees you still get a working, stably patched application even if certain cutting-edge patches are not compatible with newer versions.

---

## 5. System & Performance Settings

Access the **Settings & Tunnels** tab in the top navigation bar to fine-tune your environment:

### 5.1 Target Architecture
Sets the default system architecture (`arm64-v8a` by default) used for all app downloads and builds unless customized individually on an app card.

### 5.2 Strip Native Libraries
When enabled (`true` by default), passes `--striplibs <arch>` to Morphe CLI when targeting a specific ABI (skipped for `all`), removing unused native libraries to minimize APK size.

### 5.3 Low-Spec Mode (Recommended for Free Tier)
* **What it does**: Limits JVM heap allocation (`-Xms128m -Xmx1536m`) and directs temporary files to `./tmp`.
* **When to enable**: Essential when hosting on an [Oracle Free Tier E2.1.Micro instance](oracle-setup.md) with 1 GB RAM to prevent out-of-memory errors.

### 5.4 Run on Startup
When enabled (`false` by default), automatically triggers an initial pipeline run shortly after the AutoMorph container starts.

### 5.5 Repository Ingress & Base URL (Optional)
* **What is this for?**: Sets the primary base URL embedded in your Obtainium configuration and F-Droid repository index for APK downloads.
* **Automatic Detection**: AutoMorph automatically detects your active tunnels from `.env` (Pangolin, Cloudflare, or Tailscale) and assigns a default address.
* **When to adjust this**:
  * If you run multiple tunnels simultaneously (e.g. both Cloudflare and Pangolin) and want to choose which one your phone uses for downloads.
  * If you do not use an automated tunnel and want to enter your own custom domain or LAN IP (also configurable via `BASE_URL` in `.env`).
  * If you want to use the local delivery address (`http://localhost:8081` with Docker Compose).
* **The Options Dropdown**:
  * Only lists tunnels that are actively configured in `.env` (unconfigured tunnels are omitted).
  * Choose **Custom Outside URL** to enter a manual domain or LAN IP.

### 5.6 Timezone & Schedule Time
* **Daily Scheduled Run Time**: Specify when daily runs should execute (e.g., `03:00` for 3:00 AM).
* **System Timezone (TZ)**: Set your local IANA timezone (e.g., `America/New_York`, `Europe/London`, `Asia/Tokyo`; defaults to `Etc/UTC`) so schedules and timestamps match your local time.

### 5.7 Retention & Storage Cleanup
To prevent your storage disk from filling up:
* **Max Logs Retention**: Number of historical build log files to keep in `logs/` (default: `5`).
* **Max Original Packages**: Optional limit on downloaded/uploaded source APK versions to keep per app in `apps/original/` (leave disabled for unlimited).
* **Max Patched Packages**: Optional limit on completed patched APK releases to retain per app in `apps/patched/` (leave disabled for unlimited).

### 5.8 Upstream Proxy & Bypass (Optional)
* **What it does**: Routes all upstream connections (APKPure, APKMirror, APKCombo, Uptodown, Aptoide, Google Play Store via `goopdl`, GitHub releases, and update checks) through an HTTP or SOCKS5 proxy.
* **How to configure**:
  * `PROXY_URL`: Set your HTTP or SOCKS5 proxy (e.g. `PROXY_URL=http://127.0.0.1:8080` or `PROXY_URL=socks5://127.0.0.1:1080`).
  * `BYPASS_PROXY`: Optional comma-separated list of hosts or subnets to exclude from the proxy (e.g. `192.168.1.0/24,internal.domain`). `localhost`, `127.0.0.1`, and `flaresolverr` are always bypassed automatically.
  * If `PROXY_URL` is omitted or empty, direct connections are used.

### 5.9 FlareSolverr (Cloudflare Challenge Bypass)
* **What it does**: Bypasses Cloudflare anti-bot verification ("not allowed by policy", 403 Forbidden, and Turnstile challenges) on APKMirror, APKCombo, and other protected sources using headless Chromium.
* **How to configure**:
  * Enable the built-in FlareSolverr container in `.env`: `COMPOSE_PROFILES=flaresolverr`
  * Set `FLARESOLVERR_URL=http://flaresolverr:8191/v1` in `compose.yaml` or `.env`.
  * For an external instance, specify its URL: `FLARESOLVERR_URL=http://localhost:8191/v1`.

### 5.10 Proxy & FlareSolverr Flow
* **If only `PROXY_URL` is set**: All upstream connections are routed through the proxy.
* **If only `FLARESOLVERR_URL` is set**: Direct connections are used for standard requests, and FlareSolverr is invoked whenever Cloudflare challenges or 403 errors occur.
* **If BOTH `PROXY_URL` and `FLARESOLVERR_URL` are set**: Standard connections route through `PROXY_URL`, and when FlareSolverr is invoked for Cloudflare-protected sources, FlareSolverr is also instructed to route its browser traffic through `PROXY_URL`.

---

## 6. Custom Keystore & Seamless Updates (Morphe App Compatibility)

AutoMorph signs all patched APKs so they can be installed directly on Android devices. To make updates as smooth as possible, you can provide your own signing keystore.

### 6.1 Why Keystores Matter for Updates
On Android, an existing app can only be updated if the new APK is signed with the **exact same cryptographic key and certificate** as the currently installed version.

If an update is signed with a different key, Android will refuse the installation with a signature mismatch error (e.g., *“App not installed as package appears to be invalid”*). To install it, you would have to uninstall the app, wiping all user data and settings.

By sharing a keystore:
* APKs built by AutoMorph can be installed directly over apps patched on your phone using the Morphe app.
* Apps patched by the Morphe app can be updated directly over APKs built by AutoMorph.
* Builds can upgrade over older AutoMorph installations seamlessly.

### 6.2 Exporting and Placing Your Keystore

AutoMorph's patching engine looks for keystore files in `tools/morphe-data/`.

#### Step-by-Step Instructions:
1. **Export from the Morphe Android App**:
   * In the Morphe app, navigate to **Settings** › **Signing key** (or **Keystore**).
   * Tap **Export keystore** (saved as `Morphe.p12` or `morphe.keystore`).
2. **Copy and Rename**:
   * Copy the exported file into `tools/morphe-data/` and ensure it is named **`morphe.keystore`**:
     ```bash
     cp /path/to/Morphe.p12 ./tools/morphe-data/morphe.keystore
     ```
   > [!IMPORTANT]
   > The file must be placed in `tools/morphe-data/` and named `morphe.keystore` (even if exported as `Morphe.p12`). If not found, AutoMorph will silently generate a new default keystore instead, causing signature mismatch errors on update.
3. **Automatic Detection**:
   * AutoMorph will automatically use this keystore for all subsequent builds. No restart or container rebuild is required!

> [!NOTE]
> If you do not provide a custom keystore, AutoMorph will automatically generate a default keystore in `tools/morphe-data/` upon its first build and continue reusing it for all future builds.

---

## 7. Email Dispatcher & Build Reports

AutoMorph can send rich email build reports directly to your inbox whenever patching completes, and also serves the latest HTML build report directly in the browser at `/report`.

1. Ensure `SMTP_USERNAME` and `SMTP_PASSWORD` are defined in your `.env` file (see the [Installation & `.env` Guide](installation.md#step-2-configure-env)).
2. In **Settings & Tunnels**, click **Edit Email Settings** to launch the 5-step **Email Dispatcher Setup Wizard**:
   * **Presets & Sender**: Choose a provider preset (**Gmail / Google**, **Outlook / O365**, **Yahoo Mail**, or **Custom SMTP**) and set your sender display name/email.
   * **Server & Security**: Configure SMTP host, port, and encryption (`STARTTLS`, `Direct SSL / TLS`, or unencrypted).
   * **Recipients & Subject**: Manage recipient addresses and email subject prefix.
   * **Layout & Options**: Choose layout mode (`auto`, `compact`, or `cards`), compact threshold, and whether to attach `result.json`.
   * **Review & Test**: Click **Send Test Email** to verify your configuration.
3. Click **View Build Report** (in Settings or the Live Console) anytime to open the latest HTML build report in a new tab.

Each report contains direct download links, checksums, and patch summaries.

---

## 8. Downloading & Browsing Builds

You can download and inspect completed APKs through several convenient methods:
1. **Web Dashboard**: Click the **Download** button directly on any completed app card.
2. **Browse APKs Tab**: Explore `apps/patched/` in the web UI (or jump straight to a package via `⋮ › Browse Files`), inspect `result.json` files in the **Patch Result Audit** modal, download files, or delete old files/directories with automatic `patched.json` and feed cleanup.
3. **Notification Emails**: Click the branded download button corresponding to your active tunnel ([Pangolin, Tailscale, or Cloudflare](tunnels.md)).
4. **Mounted Host Volumes**: Completed APKs are stored directly in `./apps/patched/` on the host machine.
5. **(Optional) Automated App Managers**: If you want your phone to automatically pull updates in the background, you can optionally connect [Obtainium or F-Droid](#9-optional-obtainium--f-droid-sync).

---

## 9. (Optional) Obtainium & F-Droid Sync

> [!NOTE]
> **This feature is completely optional.**
> You can always download APKs directly from the dashboard or through your email notifications. You only need this section if you use the [Obtainium](https://github.com/ImranR98/Obtainium) Android app or an F-Droid client and want hands-free, automated app updates delivered directly to your device.

If you use Obtainium or an F-Droid client (like F-Droid, Neo Store, or Droid-ify), AutoMorph can act as a personal app repository. It automatically generates:
1. An **F-Droid v2 Repository Index** (`/repo/index-v2.json`), populated with app names, icons, and summaries from the Morphe catalog plus per-release changelogs (patch timestamp, Morphe Desktop version, patch sources, and applied patches).
2. An **Obtainium Configuration Export** (`/repo/automorph-obtainium.json`)

### 9.1 How It Works

When AutoMorph finishes building your apps, it updates these live feeds using your server's active address. Your phone's Obtainium app can periodically check this feed in the background:

```mermaid
sequenceDiagram
    autonumber
    participant AutoMorph as AutoMorph Server
    participant Feed as F-Droid Feed (/repo/index-v2.json)
    participant Phone as Android Phone (Obtainium)

    AutoMorph->>AutoMorph: Daily Patching Completes
    AutoMorph->>Feed: Updates index-v2.json & automorph-obtainium.json
    Note over Phone,Feed: Scheduled background check
    Phone->>Feed: Queries latest version & metadata
    Feed-->>Phone: Returns new APK version & download URL
    Phone->>Phone: Alerts user / Installs APK update!
```

### 9.2 1-Tap Import via Obtainium (QR Code & Deep Link)

To import one patched app, click the **Obtainium QR code** icon beside its APK download on the package card. Scan the code or tap **Add This App to Obtainium** on your phone.

To import all your patched apps at once:

1. Click the **Obtainium Sync** button in the top navigation or on the dashboard.
2. Choose how to connect:
   * **From Desktop (Scan QR Code)**: Point your phone camera or barcode scanner at the QR code. It opens an `obtainium://` deep link that prompts Obtainium to add all your apps in one tap.
   * **From Mobile (1-Tap Direct Link)**: If you are viewing the dashboard on your phone, tap **"1-Tap Add All to Obtainium"**.
   * **Manual JSON File Import**: Click **Download JSON File** to save `automorph-obtainium.json` and import it in Obtainium via **Settings** › **Import / Export** › **Import** › **From JSON file**.

> [!TIP]
> Select a delivery address your phone can reach under **Settings** › **Repository Ingress & Base URL**. See [Separate Dashboard and Delivery Ports](tunnels.md#separate-dashboard-and-delivery-ports) for tunnel and LAN setup.

> [!IMPORTANT]
> **Using Cloudflare Zero Trust or Pangolin SSO?**
> If the delivery hostname requires a login, mobile background updaters cannot solve the login prompt and will fail to download.
> Simply add a single **Bypass Rule** for:
> - `/repo/*` (covers the index, APK downloads, Obtainium export, and QR redirect `/repo/open`)
>
> See the [Remote Access & Tunnels Guide](tunnels.md#tunnel-authentication--mobile-apps-cloudflare-access--pangolin-sso) for full setup instructions.

### 9.3 Adding AutoMorph as an F-Droid Repository (Obtainium & Neo Store)

You can also add AutoMorph as an F-Droid repository feed directly in **Obtainium** or **Neo Store**:

> [!NOTE]
> Currently, the generated F-Droid repository index is unsigned. It works directly with **Obtainium** and **Neo Store** (which support unsigned repositories). Official F-Droid and Droid-ify require signed repository certificates, which will be implemented in a future update.

1. In the Obtainium sync modal, click **Copy F-Droid Repo URL** (`https://<your-url>/repo`).
2. In your mobile client:
   * **Obtainium**: Tap **Add App** › paste your repo URL as an F-Droid source.
   * **Neo Store**: Go to **Settings** › **Repositories** › tap **+** (Add) and paste the URL.

### 9.4 Seamless In-Place App Updates

When paired with a **Custom Keystore** (see [Section 6](#6-custom-keystore--seamless-updates-morphe-app-compatibility)), all updates share identical signatures. When Obtainium detects a new release, Android can update the existing app seamlessly without uninstalling or losing your data.

---

[← Previous: Installation & `.env` Guide](installation.md) | [Documentation Hub](README.md)
