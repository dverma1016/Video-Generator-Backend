# Backend

FastAPI application, background production workers and all runtime media assets.

## Local commands

```powershell
cd backend
.\scripts\setup.ps1
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Configuration is read from `backend/.env`. Copy `.env.example` when starting from a clean checkout.

## Deployment boundaries

- Ship `app/`, `migrations/`, `assets/`, `requirements.txt` and the required scripts.
- Mount `../output/` and `data/` as writable persistent volumes. The external output root is intentionally replaceable by Supabase Storage or another storage adapter.
- `assets/characters/bink/manifest.json` is the canonical host registry.
- The backend does not read runtime files from the repository root or frontend folder.

See `docs/DEPLOYMENT.md` for the complete preflight checklist.
