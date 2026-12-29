# Family Shopping List

A self-hosted, mobile-friendly **Progressive Web App (PWA)** for sharing a household shopping list in real time — backed by SQLite (WAL mode), FastAPI, and WebSocket live sync.

## Features

- **Active Shopping List** — Quick-add with catalog autocomplete, free-text quantities, tag filtering, and one-tap clear.
- **Master Catalog (All Items)** — Persistent item library with shared notes, Gmail-style tag chips, optimized WebP photo uploads (file picker, drag-and-drop, clipboard paste), full-screen lightbox, and **ZIP/JSON export & import**.
- **Bulk Add** — Paste comma- or newline-separated lists with inline quantity multipliers (`milk x2`, `2x bread`, `חלב x2`, `хлеб х3`) and live preview.
- **Change Log** — Tracks item additions, renames, note updates, tag edits, photo changes, and deletions.
- **Live Sync** — WebSocket broadcasts keep all open phones and browsers updated automatically.
- **Settings Menu** — Header gear modal with a **Config** tab (live-reloaded WAHA group sync, multi-contact message listener, and Gemini parser settings with masked secret handling) and a **Languages** tab (configurable translation rules with searchable dropdowns, add/edit/delete, and duplicate-source prevention).
- **Multilingual Translation** — Configurable item name translation (defaults to `Eng → He`, `He → Ru`, `Ru → He`) with automatic script and multi-language detection.
- **Optional Access Gate** — Protect public deployments behind a secret `/k/<ACCESS_TOKEN>` link that issues an `HttpOnly` session cookie while returning `404` to unauthenticated external requests.
- **Optional WhatsApp + Gemini Ingestion** — Pair with a [WAHA](https://waha.devlike.pro/) instance to sync public tunnel links to a group description and parse incoming shopping messages from a specific sender using Gemini structured JSON output (with free-tier → paid-key fallback).
- **Cloudflare Tunnel & Windows System Tray** — Run locally with automatic Cloudflare Quick/Named Tunnels or via an invisible PyQt6 Windows system-tray supervisor with auto-restart and logon auto-start.

---

## Quick Start (Docker Compose)

```bash
cp .env.example .env
# Edit .env if you want to set ACCESS_TOKEN, WAHA_*, or GEMINI_*
docker compose up -d --build
```

Open `http://localhost:8000` (or `https://your-host/k/<ACCESS_TOKEN>` when `ACCESS_TOKEN` is set behind a reverse proxy). Data (SQLite DB and uploaded WebP images) is persisted in the `shopping_data` Docker volume mounted at `/data`.

Check health:

```bash
curl http://localhost:8000/api/health
```

---

## Cloud PaaS Deployment (Render / Railway / Fly.io)

This repository includes both a production `Dockerfile` and a standard ASGI entrypoint (`webapp.asgi:app`).

- **Container platforms**: Deploy directly using the `Dockerfile`. Mount a persistent disk/volume at `/data` (or point `DATA_DIR` to your mount path).
- **Python buildpacks**: Install `requirements.txt` and start with:
  ```bash
  uvicorn webapp.asgi:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*'
  ```
- **Security**: Set `ACCESS_TOKEN` to a strong random string so external visitors must open `/k/<ACCESS_TOKEN>` once to set the session cookie.

---

## Local CLI & Cloudflare Tunnel

Install server dependencies:

```bash
pip install -r requirements.txt
```

Run locally without a tunnel:

```bash
python run_webapp.py --tunnel none --port 8765
```

Run with a free Cloudflare Quick Tunnel (`trycloudflare.com` + auto-generated `/k/<token>` link):

```bash
python run_webapp.py --tunnel quick --port 8765
```

Run with a Cloudflare Named Tunnel (custom domain):

```bash
CLOUDFLARE_TUNNEL_TOKEN=<your-token> python run_webapp.py --tunnel named --port 8765
```

---

## Windows System Tray (Optional)

Install desktop dependencies (adds `PyQt6` and `psutil`):

```bash
pip install -r requirements-desktop.txt
```

Launch invisibly in the system tray (double-click icon to open local URL; right-click for **Copy URL** / **Log Window** / **Close Server**):

```bash
run_webapp.bat
```

Or launch with a console window:

```bash
run_webapp_console.bat --tunnel none
```

Manage Windows logon auto-start (Scheduled Task with crash auto-restart):

```bash
python tray_webapp.py --install-autostart
python tray_webapp.py --autostart-status
python tray_webapp.py --uninstall-autostart
```

---

## Configuration & Optional WAHA + Gemini Integration

You can configure WAHA, Gemini, and translation rules directly inside the local web app via **Settings** (gear icon in the header — visible only on the local version). Changes are saved atomically to `data/config.json` and take effect live without restarting the server. API keys are masked in the UI (`Configured in config` / `From env`).

Environment variables can still be passed for container/cloud deployments (see [`.env.example`](.env.example)).

| Variable | Default | Purpose |
| --- | --- | --- |
| `PORT` | `8765` (CLI) / `8000` (Docker) | HTTP bind port |
| `DATA_DIR` | `./data` (`/data` in Docker) | Directory for `shopping.db`, `config.json`, and `uploads/` |
| `ACCESS_TOKEN` | _(empty)_ | Secret token for `/k/<token>` cookie gate |
| `CLOUDFLARE_TUNNEL_TOKEN` | _(empty)_ | Token for `--tunnel named` |
| `WAHA_ENABLED` | `false` | Enable WAHA group description sync |
| `WAHA_LISTENER_ENABLED` | `false` | Enable WAHA incoming message listener |
| `WAHA_BASE_URL` | `http://127.0.0.1:3000` | WAHA server URL |
| `WAHA_API_KEY` | _(empty)_ | WAHA API key |
| `WAHA_SESSION` | `default` | WAHA session name |
| `WAHA_GROUP_NAME` / `WAHA_GROUP_ID` | _(empty)_ | Target WhatsApp group |
| `WAHA_SENDER_NAMES` | _(empty)_ | Comma-separated contact display names/pushnames to follow (`WAHA_SENDER_NAME` is still supported) |
| `GEMINI_API_KEY` | _(empty)_ | Primary Gemini API key (free tier) |
| `GEMINI_API_KEY_PAID` | _(empty)_ | Optional fallback Gemini key on rate-limit/overload |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model name |
| `GEMINI_CUSTOM_RULES` | _(empty)_ | Optional extra household rules appended to the Gemini prompt |

Existing `data/waha.json` files are migrated automatically into Settings (and remain supported for backward compatibility). When saved through the Settings menu, unified configuration is stored in `data/config.json` under `waha`, `gemini`, and `translations`.

---

## Project Structure

```text
webapp/
  asgi.py            # Environment-configured ASGI entrypoint
  server.py          # FastAPI routes, WebSocket hub, ZIP/JSON import-export
  db.py              # SQLite WAL persistence layer
  images.py          # Image upload validation & WebP optimization wrapper
  parser.py          # Bulk text & inline quantity parser
  settings.py        # Unified config.json store, secret masking & language catalog
  translator.py      # Dynamic multilingual item name translation wrapper
  gemini_parser.py   # Optional Gemini structured JSON message parser
  waha_sync.py       # Optional WAHA group description sync
  waha_listener.py   # Optional WAHA incoming message poller
  static/            # Vanilla HTML/CSS/JS PWA frontend
  vendor/            # Self-contained generic helper modules
run_webapp.py        # Unified server, Cloudflare tunnel & WAHA launcher
tray_webapp.py       # Optional Windows PyQt6 system-tray supervisor
tests/               # Pytest suite
Dockerfile           # Production container image
docker-compose.yml   # Single-service Docker Compose setup
```

---

## Running Tests

```bash
pip install pytest
python -m pytest -v
```

Note: Desktop tray tests use `QT_QPA_PLATFORM=offscreen` and require `requirements-desktop.txt`.

---

## License

[MIT](LICENSE)
