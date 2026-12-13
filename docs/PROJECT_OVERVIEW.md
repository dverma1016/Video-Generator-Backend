# AI Story Video Studio

Turns one idea into a vertical (720×1280) English short video with a dialogue-driven script, multi-voice narration, cinematic illustrations, music and sound effects.

| Stage | Tool |
|---|---|
| Script: hook, dialogue, delivery notes, storyboard (draft + polish passes) | Gemini (`GEMINI_TEXT_MODEL`) |
| Narration: narrator + a different voice per character, with emotion directions | Gemini TTS (`GEMINI_TTS_MODEL`); edge-tts as a lighter fallback |
| Word timing for cuts | Local alignment to the narration |
| Character sheets and scene art (9:16) | You: the app writes the prompts, you make the pictures with any image AI and upload them (`IMAGE_MODE=manual`) |
| Music composed per story type (strings, drone, pulse, reverb) that follows the story's tension, plus rare effects: riser + hit on big moments | numpy synthesizer + FFmpeg (or your own tracks) |
| Camera moves, punch-ins, shake, MP4 export, validation | FFmpeg / FFprobe |

Backend is FastAPI + SQLite; frontend is React + Vite. Jobs run one at a time and can be cancelled. Retrying reuses finished voice blocks and images; editing a beat's text, or deleting an image, regenerates only that part.

## Repository layout

```text
backend/   FastAPI app, workers, assets, scripts, docs and examples
frontend/  React/Vite web app and its public assets
output/    Local generated media and runtime caches; replaceable by external storage
```

The backend code and assets are self-contained for deployment. Generated media is deliberately separated under `output/`, so it can later be replaced by a mounted volume or Supabase Storage without mixing persistent data with application code.

## Story types

Pick one on the Create page. Each type changes the script structure, the default art style, the music mood and the ending. The narrator voice is picked automatically from the type. You can also override the look per video, and write your own topic or instructions.

| Type | What it makes | Default look | Narrator · pace | Music | Big-moment sound |
|---|---|---|---|---|---|
| Suspense + Twist | True-feeling anecdote, odd detail, twist, closing lesson | Cinematic animated film | Algenib · normal | dark (A harmonic minor) | riser + boom |
| Moral story (seekh) | One choice and its consequence, a clear lesson | Soft storybook watercolour | Sadaltager · calm | warm | bell |
| Horror (darawani) | Slow dread, a wrong detail, a chilling last line (no gore) | Dark graphic novel | Algenib · slow | horror (wind, dissonance, far-off notes) | riser + shriek |
| Comedy (hasi) | Escalating everyday chaos and a punchline | Bright comedy cartoon | Puck · fast | light (bouncy groove) | ba-dum-tss |
| Emotional | Quiet family or friendship story with a tearful reveal | Soft storybook watercolour | Algenib · calm, heavy | warm | bell |
| Motivational | Struggle, setback, turning decision, breakthrough | Cinematic animated film | Fenrir · energetic | epic (war drums, strings) | riser + boom + bells |
| Mystery / Detective | A puzzle with fair clues and a reveal | Comic book | Orus · brisk | dark | riser + boom |
| Mythology & folk tales | Original Akbar-Birbal / Panchatantra-style tale | Indian miniature & epic | Sadaltager · calm | epic | riser + boom + bells |
| Kids bedtime story | Gentle animal adventure, soft lesson | Soft storybook watercolour | Achird · slow | warm | bell |
| Amazing facts / Explainer | A surprising topic explained, with diagrams | Flat explainer | Charon · fast | light | ding |
| Scam alert | A realistic fraud, the red flags and safety steps | Cinematic animated film | Orus · brisk | dark | riser + boom |

The story's characters get their own voices (by gender) from `CHARACTER_VOICES_MALE` / `CHARACTER_VOICES_FEMALE`. On top of the type's pace, each line is sped up or slowed down by its delivery note: slower for whispers and dread, faster for panic and excitement. Narrator, pace and sound per type live in `_TUNING` in `backend/app/services/formats.py`.

Looks: cinematic animated film, soft storybook watercolour, bright comedy cartoon, comic book, Indian miniature & epic, dark graphic novel, 3D animated feature, flat explainer, cinematic realistic. To add your own story type, copy an entry in `backend/app/services/formats.py`; it shows up in the app automatically.

## Setup (Windows)

1. Install Python 3.11/3.12, Node.js 20+, and FFmpeg (`winget install Gyan.FFmpeg`).
2. Double-click `start.bat` in the repository root. The first start installs the Python and frontend dependencies, creates `backend\.env` when missing, starts both servers, waits for them, and opens the studio. Later, use the same file to start immediately.
3. Open `backend\.env` and fill in:
   - `GEMINI_API_KEY` from https://aistudio.google.com/apikey. The free tier writes stories and speaks a few lines per minute (the studio paces itself, so voice takes a few minutes). Enable billing on the key's project for faster voice.
   - No OpenAI key is needed. After the story is written the app shows the image prompts; make the pictures (vertical 9:16), upload them on the Generation page (or drop them in `output/short_videos/<project>/images/` using the listed names), then press Start. Projects are named by date and serial, e.g. `2026-10-22_001`.
   - Voice settings are in `backend/.env` too: `GEMINI_TTS_MODEL` (primary voice model), `GEMINI_TTS_FALLBACK_MODELS` (tried in order when a model's free daily quota is used up), `CHARACTER_VOICES_MALE` / `CHARACTER_VOICES_FEMALE` (voices given to characters by gender) and `VOICE_SPEED`, `VOICE_DETAIL` (`high` records a fresh take whenever the emotion changes, about 20 takes for a 90 s video; `saver` merges neighbouring moods into about 15 takes to save free-tier quota). The pace also follows the situation: slower for whispers and dread, faster for panic and excitement.
4. Double-click `start.bat` again after saving the keys, then use **Settings → Run diagnostics**. For terminal use without opening a browser, run `backend\scripts\start.ps1`.

Keep keys only in `backend/.env` (git-ignored). Revoke any key you have pasted into a chat or screenshot.

## How a video is made

1. **Story.** Gemini writes about one *beat* per 3.6 seconds. A beat is one spoken line (narrator or a character), a delivery note for the voice ("hushed, ominous"), an optional pause before a reveal, and one illustration prompt. A second pass rewrites the draft as a script doctor would.
2. **Voice.** Consecutive beats by the same speaker and mood are spoken in one call. Each character has a distinct voice chosen by gender; the narrator keeps one voice. Audio is trimmed, compressed and loudness-matched, then joined with pauses. Word timings come from a transcription aligned to the script.
3. **Images.** One character sheet per character, then one image per picture change, three at a time. Each scene image is generated from the sheets of the characters in frame. Beats that continue the same picture reuse it with a punch-in.
4. **Sound.** Modelled on a measured professional reel: the voice leads and almost no energy sits above 4 kHz. The music is one continuous, deep bed composed for the video's length (strings voiced for phone speakers, a low drone, a slow legato line, a felt pulse, reverb for depth) and it follows the story's tension: calm and dark at first, more open as a twist approaches, settling at the end. It sits about 18 dB under the voice while speaking and about 13 dB under it in pauses. Effects are rare: before each of the 3-5 big moments the music dips, a riser builds and a hit lands (or a rimshot, bell or ding, by type); a faint whoosh marks only the occasional scene change in dark types. Every voice take gets a de-esser, whispers get an extra roll-off, and the final mix is gently compressed and normalised to about -15 LUFS. Turn it off in Settings or with `SOUND_DESIGN=false`. Examples of each mood are in `output/sound_previews/`.

   **Use real music instead:** drop licensed tracks into `studio_assets/music/<mood>/` (see the README there). They replace the composed bed and get the same looping, ducking and dips.
5. **Render.** Cinematic framing with eased pans, vertical drifts, intentional holds and a short damped shake on impact beats. FFmpeg exports H.264/AAC and FFprobe verifies the file.

## Cost and time (rough, for a 90 s video)

- About 25 beats → roughly 15-20 new images plus character sheets at medium quality; check current prices on the OpenAI pricing page.
- Gemini voice on the free tier is rate limited: expect 5-8 minutes for the voice step. The whole run takes roughly 15-20 minutes.

## Troubleshooting

- **OpenAI `429` / quota:** add credit at platform.openai.com → Billing. **`model not found`:** pick a model your account lists at https://platform.openai.com/docs/models.
- **Gemini voice `429`:** wait a minute and press Retry, enable billing, or set `VOICE_ENGINE=edge` (flatter, but fast).
- **Story fails with 404:** Google retires model names; set `GEMINI_TEXT_MODEL` to a current one.
- **Voice sounds off for a line:** edit the beat text or delivery in the Story Editor and retry; only that voice block is re-recorded.

## Development

Deployment layout and preflight instructions are in `backend/docs/DEPLOYMENT.md`.

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1

cd ..\frontend
npm run build
npm run dev
```

## Long videos (Explainer)

The **Long videos** page makes a 3-10 minute 16:9 explainer, in Hindi or English, with one recurring host: Bink. His complete deployable asset library and pose-selection manifest live in `backend/assets/characters/bink/`.

1. **Script:** written in small steps (outline, then one call per section), Gemini first and Groq when Gemini is busy. You read and edit it, then approve.
   **Every step stops for your approval**: script, pictures, voice and final review. Character sheets and scene pictures start after script approval. Review or replace pictures, listen to and redo voice parts, and inspect the final render and publishing kit before finishing.
2. **Pictures:** Cloudflare Workers AI (FLUX.2 klein), native 16:9. Before each image, the Bink asset manifest evaluates his action, delivery emotion and scene situation, then attaches the best matching pose while keeping the same canonical identity. The free plan allows about 80-90 pictures a day.
3. **Voice:** Gemini TTS in long takes (about a dozen calls per video). With `EXPLAINER_VOICE_ENGINE=gemini` it waits for the free daily quota instead of switching voice; `mixed` lets edge-tts fill in; `edge` uses edge-tts only.
4. **Render:** Ken Burns moves, extra cuts inside long beats, music and sound effects, chapters and YouTube details.

Every stage is saved. After a quota reset, the scheduler can resume work up to the next pending approval. A weekly scheduler can prepare a new script for review with `POST /api/explainer/auto-run` and the header `X-Cron-Secret` (set `EXPLAINER_CRON_SECRET` in `backend/.env`). Settings are in the `EXPLAINER_*` and `CLOUDFLARE_*` part of `backend/.env`; output goes to `output/long_videos/<date>_<serial>/`.

## Short videos: the same steps as the long videos

The **Short videos** page uses the same production and approval steps as Long videos. Shorts use a vertical 9:16 frame and run 30 seconds to 3 minutes. Both formats render without narration subtitles. The Shorts publishing kit includes `#Shorts`.

Long videos and Shorts use **one script format** (full guide: `backend/docs/SCRIPT_FORMAT.md`, examples in `backend/examples/video_scripts/`). Paste it under **Use my own script** on either page; the `FORMAT:` line decides what is made:

```
TITLE: दो एटम बम, एक ज़िंदगी
FORMAT: short
HOOK_TITLE: मौत दो बार आई
SETTING: Japan in August 1945: Hiroshima, shipyards, trains, burnt streets
CHARACTERS:
- यामागुची = Tsutomu Yamaguchi | male | adult | 29-year-old Japanese ship engineer, short black hair, grey 1940s work shirt

## Hook | mood=dark
! एक इंसान ने दो एटम बम हमले झेले, फिर भी बच गया। || picture: a lone burnt engineer in a ruined street || voice: stunned, low
यामागुची: बस एक दिन और, फिर मैं घर लौट जाऊँगा। || voice: tired but hopeful
```

One line = one picture; `!` marks a big reveal; `Name:` gives a character their own voice; `|| picture:` and `|| voice:` are optional directions for one line; `CHARACTERS` keeps every person looking the same in every picture. Older Short projects still open from **Old Short projects** on that page.

**Voice (new projects, long and short):** long natural takes at the speed they were spoken (no speed-up), only the best voice model, a calm natural base voice, and real emotion only on the lines that need it (a whisper, dread, a sad or serious moment, a big surprise or reveal). `EXPLAINER_VOICE_EMOTION=false` goes back to one calm direction for every take.

**Pictures (new projects):** the character sheets come from the bigger `CLOUDFLARE_SHEET_MODEL` (flux-2-klein-9b, about 6-7 pictures a day on the free plan); the scenes from `CLOUDFLARE_IMAGE_MODEL` (flux-2-klein-4b, about 80-90 a day). Every scene is asked for as one real, detailed moment (place, era, light, people that fit the story's country and time), never a timeline, map, calendar or picture with text.

## Connect YouTube (upload from the app)

1. Google Cloud Console (console.cloud.google.com) > new project > APIs & Services > Library > enable **YouTube Data API v3** and **YouTube Analytics API**.
2. OAuth consent screen: User type External, fill app name and your email, add your own Google account under "Test users". Then press "Publish app" (so the login does not expire after 7 days).
3. Credentials > Create credentials > OAuth client ID > Application type "Desktop app". Copy the Client ID and Client secret into `backend/.env` as `YOUTUBE_CLIENT_ID` and `YOUTUBE_CLIENT_SECRET`.
4. Run once: `backend\.venv\Scripts\python backend\scripts\youtube_auth.py`, log in with the Google account that owns the channel and allow upload, read-only channel and Analytics permissions. It saves `YOUTUBE_REFRESH_TOKEN` in `backend/.env`. Run it once again after upgrading an older installation whose token had upload permission only.
5. Restart the backend. A finished video now shows "Upload to my YouTube channel" (Private / Unlisted / Public).

The main dashboard reads views, watch time, average view duration/percentage, subscribers, traffic sources and retention. Impressions, CTR and 30-second retention are Studio-only fields: copy them into the dashboard's per-video snapshot form so the learning engine can use them. Notes: an unverified API project makes uploads private-only until Google's audit; the daily upload quota is about 6 videos. Custom thumbnails need a phone-verified channel.
