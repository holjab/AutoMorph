[🏠 Documentation Hub](README.md) › **Installation & `.env` Configuration**

---

# Installation & `.env` Configuration

AutoMorph runs via Docker Compose on any Linux/homelab host, Raspberry Pi, or cloud VPS (including [Oracle Cloud Free Tier](oracle-setup.md)).

> [!TIP]
> **Using a Tunnel?** If you plan to expose AutoMorph with Pangolin, Tailscale Funnel, or Cloudflare Tunnel, set up your tunnel **first** using the [Remote Access & Tunnels Guide](tunnels.md) so you have your URL and credentials ready for `.env`.

---

## Table of Contents

- [Prerequisites](#prerequisites)
- [Step 1: Prepare the Project Folder](#step-1-prepare-the-project-folder)
- [Step 2: Configure `.env`](#step-2-configure-env)
- [Step 3: Start AutoMorph](#step-3-start-automorph)
- [Step 4: Access the Web Portal](#step-4-access-the-web-portal)
- [Updating & Viewing Logs](#updating--viewing-logs)

---

## Prerequisites

* **Docker** and **Docker Compose** (`docker compose`) installed on your server — see the official [Docker Engine installation guide](https://docs.docker.com/engine/install/) if you need to install them. *(Note: `oracle-cloud-init.yaml` installs Docker automatically.)*

---

## Step 1: Prepare the Project Folder

### Standard Server / Homelab / VPS
Create a directory for AutoMorph and download [`default_compose.yaml`](../default_compose.yaml) (as `compose.yaml`) and [`example.env`](../example.env) (as `.env`):

```bash
mkdir automorph && cd automorph
curl -fsSL https://raw.githubusercontent.com/holjab/AutoMorph/main/default_compose.yaml -o compose.yaml
curl -fsSL https://raw.githubusercontent.com/holjab/AutoMorph/main/example.env -o .env
```

### If You Used `oracle-cloud-init.yaml`
The initialization script already created `~/automorph` with `compose.yaml` and `.env` inside. Enter the folder:
```bash
cd ~/automorph
```
If your instance just finished booting, you can confirm cloud-init has finished installing Docker and creating the files by checking:
```bash
tail -f /var/log/cloud-init-output.log
```
*(Press `Ctrl + C` once complete).*

---

## Step 2: Configure `.env`

Open `.env` in your editor:
```bash
nano .env
```

Configure the sections relevant to your setup:

1. **Email Reports (Optional)**:
   * `SMTP_USERNAME` & `SMTP_PASSWORD`: Required if you want automated email build reports. For Gmail, generate a 16-character [Google App Password](https://myaccount.google.com/apppasswords) rather than your regular password.
   * After starting AutoMorph, finish configuring your sender, recipients, and SMTP host/port in the Web Portal under **Settings & Tunnels** › **Edit Email Settings**.

2. **Tunnel & Remote Access (Optional)**:
   Paste the credentials from your chosen provider in the [Remote Access & Tunnels Guide](tunnels.md):
   * **Pangolin**: `PANGOLIN_ENDPOINT`, `PANGOLIN_ID`, `PANGOLIN_SECRET`, and `PANGOLIN_URL`, plus `COMPOSE_PROFILES=pangolin`.
   * **Cloudflare Tunnel**: `CLOUDFLARE_TUNNEL_TOKEN` and `CLOUDFLARE_TUNNEL_URL`, plus `COMPOSE_PROFILES=cloudflare`.
   * **Tailscale Funnel**: `TAILSCALE_FUNNEL_URL` *(runs directly on the host — do **not** add `tailscale` to `COMPOSE_PROFILES`)*.
   * *Running multiple tunnels?* Combine profiles with commas: `COMPOSE_PROFILES=cloudflare,pangolin`.

3. **Google Play Authentication (Recommended on Cloud VPS / Oracle)**:
   Anonymous Aurora Store dispenser tokens are frequently rate-limited or blocked on datacenter IP ranges (especially Oracle Cloud). For reliable Play Store downloads, configure a dedicated, disposable Google account:
   * `GOOPDL_ACCOUNT_EMAIL`: Your disposable Google account email.
   * `GOOPDL_AAS_TOKEN`: Your generated AAS token (see the [apkeep Google Play Guide](https://github.com/EFForg/apkeep/blob/master/USAGE-google-play.md) for how to generate one).
   > [!WARNING]
   > It was recommended to  use a secondary, disposable Google account.

4. **Optional Extras**:
   * `AUTOMORPH_PASSWORD` (and optionally `AUTOMORPH_USERNAME`, default `admin`): Enables a login for the dashboard and API. The Obtainium/F-Droid feed under `/repo` stays public so your devices can still update. Strongly recommended, and required whenever AutoMorph is reachable from the internet.
   * `PUID` / `PGID`: User and group ID the container runs as (default `1000`/`1000`, Unraid: `99`/`100`). On start, AutoMorph changes ownership of `apps/` and `tools/` to this user once and then drops root privileges.
   * `GITHUB_TOKEN`: Optional GitHub Personal Access Token to avoid GitHub's 60 req/hr anonymous API rate limit (no special permissions needed for public repos) and to access **private** GitHub patch repositories (requires a fine-grained PAT with **Contents: Read-only** on the repo(s), or a classic PAT with the `repo` scope). Recreate the container after changing `.env`.
   * `BASE_URL`: Optional fallback external or LAN URL (e.g. `http://192.168.1.100:8080` or `https://automorph.example.com`) embedded in Obtainium and F-Droid feeds when not using a tunnel.

To save and exit in `nano`: press `Ctrl + O`, `Enter`, then `Ctrl + X`.

---

## Step 3: Start AutoMorph

1. Pull the latest AutoMorph image:
   ```bash
   docker compose pull
   ```
2. Start the container(s) in the background:
   ```bash
   docker compose up -d
   ```
3. Verify the containers are running:
   ```bash
   docker compose ps
   ```

---

## Step 4: Access the Web Portal

* **Local / LAN**: Open `http://localhost:8080` (or `http://<server-ip>:8080`).
* **Pangolin or Cloudflare Tunnel**: Open your configured `PANGOLIN_URL` or `CLOUDFLARE_TUNNEL_URL`.
* **Tailscale**: Open your MagicDNS / Funnel URL.

Continue to the [User Guide & Web Interface](user-guide.md) to add packages, customize patches, and configure schedules or Obtainium/F-Droid sync.

---

## Updating & Viewing Logs

### Update AutoMorph
```bash
cd ~/automorph
docker compose pull && docker compose up -d
```

### Inspect Live Logs
```bash
# Main AutoMorph application logs
docker compose logs -f automorph

# Pangolin tunnel logs (if enabled)
docker compose logs -f pangolin

# Cloudflare tunnel logs (if enabled)
docker compose logs -f cloudflared
```

---

[← Previous: Remote Access & Tunnels Guide](tunnels.md) | [Documentation Hub](README.md) | [Next: User Guide →](user-guide.md)
