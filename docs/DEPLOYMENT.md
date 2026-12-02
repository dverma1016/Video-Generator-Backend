# Deployment layout

The repository is a two-application workspace. Backend runtime files are fully self-contained under `backend/`; the frontend is fully self-contained under `frontend/`:

```text
backend/
  app/
  assets/
    characters/bink/
      manifest.json
      reference/
      sheets/
      poses/
      overlays/
    backgrounds/bink/studio.png
    channel_branding/
    fonts/
    music/
    sfx/
  docs/
  examples/
  migrations/
  scripts/
  .env
  requirements.txt
frontend/
  src/
  public/
  package.json
output/
  short_videos/
  long_videos/
  clip_videos/
```

Relative backend paths are resolved from the `backend/` directory, except `output/` and `studio_assets/`: they sit next to `backend/` in the project folder (`../output`, `../studio_assets`). Paths inside `studio_assets/characters/bink/manifest.json` are relative to the Bink directory, so the backend can be deployed without the frontend or repository-root files.

## Files that must be shipped

- `backend/` for the API/worker deployment
- built `frontend/dist/` for static frontend hosting, or `frontend/` when the host builds it
- runtime configuration from `backend/.env` or equivalent host environment variables

`output/` and `backend/data/` are writable runtime data and should use persistent volumes in a container deployment. `output/` is outside both applications by design, making it the migration boundary for a future Supabase Storage implementation.

## Pre-deployment validation

Run:

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\validate_bink_assets.py
.\.venv\Scripts\python.exe -m pytest
cd ..\frontend
npm run build
```

The asset validator fails when the manifest references a missing pose, overlay, model sheet or identity image.

## Environment overrides

The defaults need no override when the repository layout is preserved. When assets are mounted elsewhere, set:

```text
EXPLAINER_CHARACTER_ROOT=/absolute/path/to/studio_assets/characters/bink
EXPLAINER_CHARACTER_MANIFEST=/absolute/path/to/studio_assets/characters/bink/manifest.json
EXPLAINER_CHARACTER_IMAGE=/absolute/path/to/studio_assets/characters/bink/reference/host.png
```

Never mount an older Bink folder over the canonical directory; `identity_version` in the manifest must remain `2026-v2` unless a deliberate future character migration updates every asset together.

## Putting the backend on a server (on hold)

Deployment is on hold for now: the studio runs on your own computer. When it is time, the backend needs ffmpeg, a disk that stays (`../output`, `../studio_assets` and `data/`) and ONE long-running process (the production jobs and schedulers live inside it), so a serverless host cannot run it. A free tunnel such as Cloudflare Tunnel can publish the backend of your own computer without moving anything.

### Only the studio frontend may use the backend

Set in the backend environment:

| Name | Value |
|---|---|
| `API_ACCESS_KEY` | a long random secret: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `ALLOWED_ORIGINS` | the frontend's address, for example `https://your-studio.vercel.app` |

With the key set, every `/api` call without the header `X-Studio-Key: <the key>` gets `403`, and `/docs` is off. The frontend's server (`frontend/src/proxy.ts`) adds the header; the browser never sees the key. Put the SAME key in the frontend's `API_ACCESS_KEY`. Without a key the backend is open: fine on your own computer, never on the internet.

### Order of a first deploy

1. Make the key. 2. Deploy the backend with `API_ACCESS_KEY` and `ALLOWED_ORIGINS` (use the frontend address you expect; change it later if needed). 3. Deploy the frontend with `BACKEND_URL`, `API_ACCESS_KEY` and `STUDIO_PASSWORD` (see `frontend/.env.example`). 4. Open the frontend; the Dashboard should load without errors. 5. Run `scripts/youtube_auth.py` on your computer and put the YOUTUBE_* values into the backend environment (the Google sign-in cannot run on the server).
