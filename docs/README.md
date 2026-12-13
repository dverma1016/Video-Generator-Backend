# READ THIS FIRST (every AI and every person, before changing or generating anything)

This studio makes YouTube videos (long 16:9 and Shorts 9:16) for two channels: **bink** (cartoon guide Bink, shown and connected) and **binkai** (no Bink, science, real subjects look real).
Stack: FastAPI backend in `backend/`, Next.js frontend in `frontend/`, videos in `output/long_videos/<id>/`, draft scripts in `draft_scripts/`, own sound files in `studio_assets/`.
Run: double-click root `start.bat` (first run also installs missing dependencies; stops old servers; backend :8000, frontend :5173, then opens the studio). Free tools only. Windows 11.

## The owner's goal
Viral videos that give viewers real value for their time. A bad video wastes the viewer's time, so **quality is checked, never skipped**. The owner reviews each step and approves it; do not change things that were not asked for.

## Documents (read the ones for your task)
| File | What it holds |
|---|---|
| `VIDEO_RULES.md` | The rules every video must meet (length, pacing, voice, sound, pictures, Shorts, publishing). **Read always.** |
| `visual_themes.py` (code) | The 10 picture looks and their prompt/check text. |
| `SCRIPT_BRIEF.md` | Brief for anyone who writes a script (size, structure, pauses, real footage, checklist). **Give it to any AI that writes a script.** |
| `SCRIPT_FORMAT.md` | Exact text format the importer reads (`TITLE:`, `## Section`, `!`, `|| picture:`, `|| voice:`, `|| pause:`, `|| stock:`, `|| diagram:`, `|| parallax:`, `|| layers:`). |
| `PARALLAX_WORKFLOW.md` | Active depth/parallax design: which pictures get it, camera moves, layered PNG plates. |
| `LAYERS.md` | Layer-by-layer scene maker (flux-1-schnell + rembg + drawn foreground): decisions, results, next steps. |
| `PARALLAX.md` | The depth engine only (model, layers, limits). |
| `PROJECT_OVERVIEW.md` | Setup, repository layout, how a video is made, troubleshooting, YouTube connection. |
| `DEPLOYMENT.md` | Putting the studio on a server. |
| `CHANGELOG.md` | Dated list of every change and why. |

## Rules for whoever changes this project
1. **Read `VIDEO_RULES.md` and this file before you start.** Do not generate or import a script before reading `SCRIPT_BRIEF.md`.
2. **Every change updates the docs in the same piece of work** (the right file above plus one line in `CHANGELOG.md`: date, what, why, files). A change without docs is unfinished.
3. **When the owner cancels or removes something, delete it** from code, UI and docs, and list it under "Cancelled" below so nobody brings it back.
4. Check your work before saying it is done: run `backend\.venv\Scripts\python -m pytest tests -q` (10 tests in `test_publish.py`, `test_channels.py` and similar fail since before and are known), type-check the frontend with `npx tsc --noEmit`, and look at real output (pictures, listen to the voice).
5. Never print or commit secrets (`backend/.env`). No API keys in docs.
6. Real pictures and the voice must be looked at and listened to. Say honestly what was not checked.

## Current decisions (they hold until the owner changes them)
- 2560x1440 render, one picture per scene (no wide/close flipping), pictures 1920 px.
- Cloudflare/Gemini/Groq key pool with up to 20 account slots (`keypool.py`, quota page in the UI).
- Unified pipeline: Shorts use the long pipeline (`format: short`).
- One signature narrator voice; emotion only where the line needs it.
- Strict picture check ON for every picture, with the character references.
- Picture look per channel: Bink = Anime film, Bink AI = Clay stop-motion (chosen by the owner 2026-12-12 from sample pictures); a video can override it.
- Selective parallax (Auto) with different camera moves; All mode optional.

## Cancelled / removed on purpose (do not re-add)
- On-screen subtitles/captions in videos (off on purpose).
- The "Clip" page of the frontend (removed).
- 1080p as the long-video resolution and the 3.5 s / 100-cuts / 60:40 stock plan of the old blueprint (replaced by the rules in `VIDEO_RULES.md`; the old `viral_long_video_blueprint.md` was deleted).
- A separate voice for every character (replaced by one signature narrator).
- Parallax on every picture with one kind of move (replaced by selective parallax with varied moves).

## Open work, in the owner's order (update this list as items finish)
1. Script: length 6+ minutes, pauses, real footage and diagrams (done: format, limits, brief; next: rewrite the draft scripts 08 to 13).
2. Voice: one signature voice and no outro burst (done in code; verify by listening on a new video).
3. Sound effects: situational sounds restored (`EXPLAINER_SYNTH_SFX=true`); real sound files in `studio_assets/sfx/` would sound better.
4. Theme: DONE in code (10 looks, owner picks one, all pictures and the check follow it). Next: the owner makes the samples for a project, picks one, and checks the result on real pictures.
5. Picture quality and strict checker: one style, crisp and detailed, no collage/letterbox/wrong-era clothes.
6. Layered parallax (anime style, separate background/midground/foreground PNGs): DONE in code for the Bink channel (`LAYERS.md`): 3 layers per scene, layers visible in the scene list; next: run a real video after the quota reset and tune.
7. Title, thumbnail and reach (DONE in code 2026-12-13: packaging gate, thumbnail check, opening check, reach dashboard for both channels; next: owner types Studio impressions/CTR, new videos are made with these rules and measured): use the channels' real YouTube analytics (the YouTube login must be reconnected first: `youtube_auth.py --channel both`).
