# AI Story Video Studio

Turns one idea into a vertical (720×1280) English short video (for English-speaking YouTube audiences). You choose the **story type**; the script is dialogue-driven with a hook and a payoff that fits the type; a multi-voice human-sounding narration; cinematic illustrations that cut every few seconds; word-by-word highlighted Hinglish captions; and a quiet music/sound-effect bed.

| Stage | Tool |
|---|---|
| Script: hook, dialogue, delivery notes, storyboard (draft + polish passes) | Gemini (`GEMINI_TEXT_MODEL`) |
| Narration: narrator + a different voice per character, with emotion directions | Gemini TTS (`GEMINI_TTS_MODEL`); edge-tts as a lighter fallback |
| Word timing for captions | Local: the words are laid over the moments the voice actually sounds (no paid service) |
| Character sheets and scene art (9:16) | You: the app writes the prompts, you make the pictures with any image AI and upload them (`IMAGE_MODE=manual`) |
| Music composed per story type (strings, drone, pulse, reverb) that follows the story's tension, plus rare effects: riser + hit on big moments | numpy synthesizer + FFmpeg (or your own tracks) |
| Camera moves, punch-ins, shake, captions, MP4 export, validation | FFmpeg / FFprobe |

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
2. Run `backend\scripts\setup.ps1`.
3. Open `backend\.env` and fill in:
   - `GEMINI_API_KEY` from https://aistudio.google.com/apikey. The free tier writes stories and speaks a few lines per minute (the studio paces itself, so voice takes a few minutes). Enable billing on the key's project for faster voice.
   - No OpenAI key is needed. After the story is written the app shows the image prompts; make the pictures (vertical 9:16), upload them on the Generation page (or drop them in `output/short_videos/<project>/images/` using the listed names), then press Start. Projects are named by date and serial, e.g. `2026-10-22_001`.
   - Voice settings are in `backend/.env` too: `GEMINI_TTS_MODEL` (primary voice model), `GEMINI_TTS_FALLBACK_MODELS` (tried in order when a model's free daily quota is used up), `CHARACTER_VOICES_MALE` / `CHARACTER_VOICES_FEMALE` (voices given to characters by gender) and `VOICE_SPEED`, `VOICE_DETAIL` (`high` records a fresh take whenever the emotion changes, about 20 takes for a 90 s video; `saver` merges neighbouring moods into about 15 takes to save free-tier quota). The pace also follows the situation: slower for whispers and dread, faster for panic and excitement.
4. Run `backend\scripts\start.ps1`, open http://127.0.0.1:5173 and use **Settings → Run diagnostics**.

Keep keys only in `backend/.env` (git-ignored). Revoke any key you have pasted into a chat or screenshot.

## How a video is made

1. **Story.** Gemini writes about one *beat* per 3.6 seconds. A beat is one spoken line (narrator or a character), a delivery note for the voice ("hushed, ominous"), an optional pause before a reveal, and one illustration prompt. A second pass rewrites the draft as a script doctor would.
2. **Voice.** Consecutive beats by the same speaker and mood are spoken in one call. Each character has a distinct voice chosen by gender; the narrator keeps one voice. Audio is trimmed, compressed and loudness-matched, then joined with pauses. Word timings come from a transcription aligned to the script.
3. **Images.** One character sheet per character, then one image per picture change, three at a time. Each scene image is generated from the sheets of the characters in frame. Beats that continue the same picture reuse it with a punch-in.
4. **Sound.** Modelled on a measured professional reel: the voice leads and almost no energy sits above 4 kHz. The music is one continuous, deep bed composed for the video's length (strings voiced for phone speakers, a low drone, a slow legato line, a felt pulse, reverb for depth) and it follows the story's tension: calm and dark at first, more open as a twist approaches, settling at the end. It sits about 18 dB under the voice while speaking and about 13 dB under it in pauses. Effects are rare: before each of the 3-5 big moments the music dips, a riser builds and a hit lands (or a rimshot, bell or ding, by type); a faint whoosh marks only the occasional scene change in dark types. Every voice take gets a de-esser, whispers get an extra roll-off, and the final mix is gently compressed and normalised to about -15 LUFS. Turn it off in Settings or with `SOUND_DESIGN=false`. Examples of each mood are in `output/sound_previews/`.

   **Use real music instead:** drop licensed tracks into `studio_assets/music/<mood>/` (see the README there). They replace the composed bed and get the same looping, ducking and dips.
5. **Render.** Constant-scale cinematic framing with eased pans, vertical drifts and intentional holds (no animated zoom), a short damped shake on impact beats, captions with the spoken word highlighted, then H.264/AAC and an FFprobe check.

## Cost and time (rough, for a 90 s video)

- About 25 beats → roughly 15-20 new images plus character sheets at medium quality; check current prices on the OpenAI pricing page.
- Gemini voice on the free tier is rate limited: expect 5-8 minutes for the voice step. The whole run takes roughly 15-20 minutes.

## Troubleshooting

- **OpenAI `429` / quota:** add credit at platform.openai.com → Billing. **`model not found`:** pick a model your account lists at https://platform.openai.com/docs/models.
- **Gemini voice `429`:** wait a minute and press Retry, enable billing, or set `VOICE_ENGINE=edge` (flatter, but fast).
- **Story fails with 404:** Google retires model names; set `GEMINI_TEXT_MODEL` to a current one.
- **Voice sounds off for a line:** edit the beat text or delivery in the Story Editor and retry; only that voice block is re-recorded.
- **Captions look wrong:** `FONTS_DIR` must contain Arial (default `C:/Windows/Fonts`).
- **A Hinglish caption is spelled oddly:** transliteration is rule based; add the word to `_COMMON` in `backend/app/services/hinglish.py`.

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

## Clip Shorts (separate from the animation studio)

The **Clip Shorts** page cuts vertical, captioned Shorts out of a long video: transcript with Groq Whisper, the most engaging self-contained moments picked by a model, 9:16 clips with word-by-word captions, and a title, description and credit line for each. Output goes to `output/clip_videos/<date>_<serial>/`. Settings are in the `CLIPS_*` section of `backend/.env`.

It only accepts videos you own, videos published under a Creative Commons licence (the credit line is added to every description), or videos whose owner gave you written permission. Cutting other creators' videos without permission leads to copyright claims or strikes and is not eligible for monetization under YouTube's reused-content policy.

## Long videos (Explainer, separate from the animation studio and Clip Shorts)

The **Long videos** page makes a 3-10 minute 16:9 explainer, in Hindi or English, with one recurring host: Bink. His complete deployable asset library and pose-selection manifest live in `backend/assets/characters/bink/`.

1. **Script:** written in small steps (outline, then one call per section), Gemini first and Groq when Gemini is busy. You read and edit it, then approve.
   **Every step stops for your approval** (script, pictures, voice, then the final review render): on the pictures you can make a new one, change its text or upload your own; on the voice you can play each part and redo any of them; final QC checks the rendered file before the publishing kit. Tick "do not stop for my approval" to skip all the stops.
2. **Pictures:** Cloudflare Workers AI (FLUX.2 klein), native 16:9. Before each image, the Bink asset manifest evaluates his action, delivery emotion and scene situation, then attaches the best matching pose while keeping the same canonical identity. The free plan allows about 80-90 pictures a day.
3. **Voice:** Gemini TTS in long takes (about a dozen calls per video). With `EXPLAINER_VOICE_ENGINE=gemini` it waits for the free daily quota instead of switching voice; `mixed` lets edge-tts fill in; `edge` uses edge-tts only.
4. **Render:** Ken Burns moves, extra cuts inside long beats, music and sound effects, chapters and YouTube details.

Every stage is saved. When a free daily limit runs out the project pauses and continues by itself (the backend checks every 2 minutes). A weekly scheduler can start a new video with `POST /api/explainer/auto-run` and the header `X-Cron-Secret` (set `EXPLAINER_CRON_SECRET` in `backend/.env`). Settings are in the `EXPLAINER_*` and `CLOUDFLARE_*` part of `backend/.env`; output goes to `output/long_videos/<date>_<serial>/`.

## Short videos: the same steps as the long videos

Since 2026-11-18 a Short is made by the **same pipeline and page as a long video**, only vertical (9:16, 1080x1920) and 30 seconds to 3 minutes long. The **Short videos** page looks like the Long videos page: research the topic, then Script -> Visuals -> Voice -> Final QC -> Publish, with your approval at each step (tick "Do not stop for my approval" to skip the stops). The Shorts get everything the long videos have: a character sheet for every person of the story (so the hero looks the same in every picture), the visual bible, the picture check, music that follows each part of the story, the story sounds from `backend/assets/sfx/`, captions and the hook title on top, and a publishing kit with `#Shorts` (no custom thumbnail: YouTube shows a frame of the Short).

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
