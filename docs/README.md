# AutoMorph Documentation Hub

Welcome to the **AutoMorph** documentation! AutoMorph is completely self-hosted and runs anywhere Docker is supported — whether on your own home server, homelab (Unraid, Proxmox, TrueNAS), Raspberry Pi, or a cloud VPS.

---

## 📚 Guides & Documentation

Choose a guide below to get started:

### ☁️ [1. Oracle Cloud Free Tier Setup (Optional)](oracle-setup.md)
* *Optional guide for users without a server*: Learn how to launch an **Always Free** VPS on Oracle Cloud Infrastructure (OCI).
* Step-by-step walkthrough covering instance creation, shape selection (`VM.Standard.E2.1.Micro`), automated setup via cloud-init, and connecting via SSH.
* *(Already have a homelab, home server, or VPS? Skip this and start at Step 2 or Step 3 below!)*

### 🚇 [2. Remote Access & Tunnels Guide](tunnels.md)
* Set up a tunnel **before** configuring `.env` so you have your access URL and tokens ready:
  * **🔴 Pangolin**: Quickest setup, free public URL (or custom domain), zero domain cost required.
  * **🔵 Tailscale Funnel**: Zero-cost public HTTPS endpoint or private mesh access.
  * **🟠 Cloudflare Tunnels**: Best choice if you own a custom domain.
* Clear explanation of tunnel tokens, compose profiles, and how links are generated in email reports.

### 🚀 [3. Installation & `.env` Configuration](installation.md)
* Applies identically to **any** Docker host (home server, homelab, Raspberry Pi, other VPS, or Oracle Cloud):
  * Downloading `compose.yaml` (`default_compose.yaml`) and `.env` (`example.env`).
  * Configuring SMTP email alerts, tunnel profiles/tokens, Google Play AAS auth, and optional `GITHUB_TOKEN`/`BASE_URL`.
  * Launching with `docker compose up -d`, updating containers, and inspecting logs.

### 📖 [4. User Guide & Web Interface](user-guide.md)
* Comprehensive tour of the web portal:
  * Adding and configuring packages with the 5-step wizard (per-app architecture and per-repo pre-release channels).
  * Managing upstream **Patch Repos**, checking for updates, and customizing patch options & **patch aliases**.
  * Triggering builds, **custom/local-only patch runs**, daily schedules, and understanding **patching strategies (Strategy 1 vs. 2)**.
  * Using a **custom keystore** for seamless in-place updates with the Morphe mobile app.
  * Enabling **Low-Spec Mode**, **Strip Native Libraries**, **Run on Startup**, and storage retention limits.
  * Understanding **download priority order**, adding **custom app sources** (`custom_sources.yaml`), and **uploading base packages** manually.
  * Setting up automated email build notifications, viewing HTML build reports, browsing/cleaning up APKs, and selective app removal.
  * *(Optional)* Connecting with **Obtainium & F-Droid** for automated app updates directly on Android.


---

## 🗺️ Recommended Setup Flow

```mermaid
graph TD
    A[1. Choose Server<br/>Your Own Server OR Optional Oracle VPS] --> B[2. Choose & Setup Tunnel<br/>Pangolin, Tailscale Funnel, or Cloudflare]
    B -->|Obtain URLs & Tokens| C[3. Install & Configure .env<br/>compose.yaml + .env Settings]
    C --> D[4. Launch AutoMorph<br/>docker compose up -d]
    D --> E[5. Open Web Portal<br/>Add Packages & Customise Patches]
    E --> F[6. Enjoy Automated Daily Builds<br/>& Email Download Links]
```

---

## ⚙️ Key Configuration Files

* [`default_compose.yaml`](../default_compose.yaml): Baseline Docker Compose specification with built-in profiles for Cloudflare and Pangolin.
* [`example.env`](../example.env): Environment template for SMTP credentials, Google Play authentication, optional `GITHUB_TOKEN`/`BASE_URL`, and tunnel tokens.
* [`oracle-cloud-init.yaml`](../oracle-cloud-init.yaml): Cloud-init provisioning script for Oracle instances (swaps, Docker, MTU clamping, and templates).

---

## 💡 Quick Tips

* **Low RAM Instances**: Always enable **Low-Spec Mode** in the Web Portal under *Settings* when hosting on a 1GB RAM instance.
* **Inspect Logs**: Run `docker compose logs -f automorph` from your project folder to observe active builds and server events.

---

[← Back to Main Repository](../README.md)
