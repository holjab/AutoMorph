<div align="center">
  <img src="images/logo.png" alt="AutoMorph Logo" width="340">
  <p><br>A self-hosted tool for automatically patching and distributing Android packages, built on Morphe Desktop.</p>
</div>

## Key Features

- **Automated repo tracking & rebuilds:** Monitors GitHub and GitLab patch repositories (including per-repo pre-release channels) and automatically rebuilds when patches update, even if the app version hasn't changed.
- **Automatic APK downloads & manual uploads:** Downloads base APKs automatically via custom/known developer sources (HTML & GitHub Releases), Google Play, and fallback mirrors (Uptodown, APKCombo, APKPure, Aptoide), or upload `.apk`, `.xapk`, `.apkm`, and `.apks` files directly from the web portal.
- **Email notifications, build reports & web portal:** Get email alerts with direct download links whenever a patch succeeds, inspect live logs and HTML build reports, or download builds directly from the web portal. *A dedicated Android app for notifications and downloads is planned.*
- **Optional Obtainium & F-Droid sync:** Supports 1-tap Obtainium sync and an F-Droid compatible repository feed (`/repo/index-v2.json`) with rich metadata and patch changelogs for automated phone updates.
- **Scheduled, manual, or custom builds:** Run automatically once a day (and optionally on startup), trigger a full or single-app build, or run against a specific/local cached version.
- **Free hosting:** Designed to run within the free tier of Oracle Cloud Infrastructure.
  - Works with free **Pangolin tunnels** or **Tailscale Funnel** for a URL to access the web portal and downloads.
  - Supports **Cloudflare Tunnels** if you use a custom domain.

## Screenshots

### Control Center & Dashboard
<!-- Screenshot placeholder: Save a screenshot of the main dashboard to images/dashboard.png -->
![AutoMorph Dashboard](images/dashboard.png)

### Add Package Wizard
![Add Package Wizard](images/add_package.png)

### Settings & Tunnels
![Settings & Tunnels](images/settings.png)

## Documentation

For full step-by-step guides, visit our **[Documentation Hub](docs/README.md)**:

* ☁️ **[Oracle Free Tier Setup Guide (Optional)](docs/oracle-setup.md)**: Optional guide to launch a free VPS on Oracle Cloud (skip if you already have your own server!).
* 🚇 **[Remote Access & Tunnels Guide](docs/tunnels.md)**: Expose your portal securely with free HTTPS via Pangolin, Tailscale Funnel, or Cloudflare Tunnels.
* 🚀 **[Installation & `.env` Configuration](docs/installation.md)**: Step-by-step Docker Compose & `.env` setup (identical for homelabs, VPSs, and Oracle Cloud).
* 📖 **[User Guide & Web Interface](docs/user-guide.md)**: Managing packages, customizing patch options, daily schedules, Obtainium / F-Droid sync, and email notifications.

## Prerequisites

- Docker & Docker Compose

## Quick Start

1. Set up your preferred [remote tunnel](docs/tunnels.md) (Pangolin, Tailscale Funnel, or Cloudflare) to obtain your URL and tokens (optional if running locally).
2. Download `compose.yaml` (from [`default_compose.yaml`](default_compose.yaml)) and [`example.env`](example.env).
3. Fill in your details and tunnel credentials in `example.env`, then rename it to `.env` (see the [Installation & `.env` Guide](docs/installation.md) for all options).
4. Run:

   ```bash
   docker compose pull
   docker compose up -d
   ```

5. Open your web portal via your configured tunnel or local URL (`http://localhost:8080`). For detailed configuration, see the [User Guide](docs/user-guide.md).

## A Note on AI

AutoMorph started as a personal project to practise and improve my Python skills. I wrote the vast majority of the backend and core logic myself. The web interface was mostly written with AI assistance, with me guiding the development.

## Acknowledgements

- **Morphe Desktop**
- **Obtainium** - Heavily inspired the package scraping and discovery methods.
- **goopdl** - For downloads from Google Play: https://github.com/Villoh/goopdl
