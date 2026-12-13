# Video rules (current): how every video must be made

Single source of truth for the creative and quality rules. If code and this file disagree, fix the code or fix this file in the same change, and add a line to `CHANGELOG.md`.
Things the owner cancelled are listed at the end of `README.md`: do not bring them back.

## Goal
Viral YouTube videos that give the viewer real value for their time. A weak video wastes the viewer's time and the channel's reputation: quality before quantity.

## Long video (16:9, 2560x1440)
- **Length: 6 to 8 minutes** (never 2 to 3). 55 to 70 beats of 9 to 14 spoken words, about 700 to 900 Hindi words. A pasted script under 5.5 minutes is refused (`EXPLAINER_IMPORT_MIN_MINUTES`). Writer's brief: `SCRIPT_BRIEF.md`.
- **Hook** in the first line (a question or a shocking true fact), no greeting, no jargon in the first 30 seconds.
- **Pacing:** the voice does not run non-stop. A silence of 1.5 to 2.5 s (`|| pause:`) before or after a big fact, with the music rising, 4 to 7 times per video, so the viewer can look at the picture. Beats longer than a few seconds get extra cuts (the editor crops closer) so a picture never sits still for more than about 4.5 s.
- **Real things, not only cartoons:** about 1 beat in 4 shows real stock footage (`|| stock:`) or a real diagram (`|| diagram:`), never in the first two beats, never two in a row. If nothing is found the beat falls back to a picture. A video with none is wrong.
- **One look per video:** the Bink channel's default look is **Anime film**, the Bink AI channel's is **Clay stop-motion** (`BINK_THEME`, `BINKAI_THEME`); the owner can pick another of the 10 looks for one video (before the script is approved; with no default set it must be chosen) (`visual_themes.py`: flat 2D, watercolour storybook, 3D animated film, anime film, paper-cut diorama, graphic-novel ink, clay, retro screen-print, dark painterly, cinematic realistic), shown as sample pictures of the same scene (Script tab > Picture look; `EXPLAINER_REQUIRE_THEME`). The chosen style text goes into every picture prompt and into the strict check (`wrong style`). Every picture of one video has that style (no mixing of flat 2D and Pixar-like 3D), no collage or panels (found by a pixel seam check and by a Gemini question for every picture), no black bars (a sure pixel check finds letterbox: `picture_check.has_black_bars`), no text in the picture, people dressed for the story's era (`ERA_LOCK`). A strict checker looks at every picture against its references (`picture_check.py`); pictures that still fail are listed in red and must be regenerated, never hidden. Code: `explainer.py` (`build_image_prompt`, `ERA_LOCK`).
- **Characters:** a recurring cartoon guide (Bink) appears in at most 2 of 10 pictures and never in two in a row (Bink channel). The BinkAI channel has no Bink: science, real subjects look real.

## Voice
- **One signature narrator for the whole video** (`EXPLAINER_NARRATOR_VOICE`, default Algenib). Quoted lines of story characters are read by the same narrator (`EXPLAINER_SINGLE_VOICE=true`); the feeling comes from the delivery note, never from another voice. Set it false only to give characters their own voices.
- Calm natural base voice, real emotion only on the lines that need it (whisper, dread, sadness, reveal) (`voice_emotion`).
- Every take ends clean: the speech model appends a fixed 0.15 to 0.25 s outro burst to many takes; `voice_agent.outro_cut` removes it (it is found by the digital-silence gap inside it). Takes made before this cleaner are repaired in place on the next voice step (`CLEANUP = speech-only-v2`).

## Sound
- Music bed per section mood, ducked under the voice (about -18 dB speaking, -10 dB in pauses), swelling +6 dB in dramatic pauses, final mix about -14 LUFS, true peak -1 dB.
- Short effects (whoosh on some cuts, hits on reveals) and story sounds that fit the scene (rain, fire, footsteps, water, thunder...), planned by `foley.py`. Restrained: situational, never constant. Your own files in `studio_assets/sfx/<name>/` win; a sound without a file is made by the studio itself (`EXPLAINER_SYNTH_SFX=true`). With it false, most sounds disappear.

## Depth (parallax)
Selective 2.5D camera only where depth helps, different moves, optional layered PNG plates. See `PARALLAX_WORKFLOW.md` (active) and `PARALLAX.md` (engine).
**Bink channel: every scene is made in separate layers (as many as the scene needs)** (place / figure / near grass or branch) and always gets the depth camera; the Bink AI (clay) channel is not changed. See `LAYERS.md`.

## Shorts (9:16)
- Same pipeline as long videos (script, pictures, voice, music, render), vertical pictures, one strong subject, large and close, main action in the middle 60% (top 10%, bottom 28% and right 12% are covered by the YouTube interface).
- First 3 seconds: no slow intro, an immediate secret, danger, surprise or curiosity gap. Short punchy lines (7 to 11 words). Last line connects back to the first (loop) or leaves a question.
- Length is what the story needs, under about 3 minutes.

## Title, thumbnail, publishing
- Curiosity hook, no false clickbait, title at most 70 characters, thumbnail text of 2 to 9 words (big line 1 to 4), cartoon-locked thumbnail.
- **Packaging gate (`services/packaging_check.py`, runs in `explainer_package.build_metadata`):** every title and thumbnail headline needs a number or two words of the video's own subject, must not start with a pointing word (ye, yeh, wo, is, this, that), titles at most 70 characters. A failing text is written again once with the reasons; what still fails is listed as `packaging_notes` ("PACKAGING CHECK" in the kit and on the page). Nothing is dropped, nothing blocks.
- **Finished thumbnail check:** the kit page has "Check my finished thumbnail" (`POST /api/explainer/projects/{id}/thumbnail-check`): size, blur, misspelled/cut words, censor blocks or AI damage, and whether the picture shows an EVENT (the danger or strange thing itself) instead of someone pointing. It is a hint from a vision model, not proof (it does not give the same answer every time).
- **Opening:** the first line carries the payoff (see `SCRIPT_BRIEF.md`); `script_review.opening_flags` marks a greeting or a first 30 seconds without a hook. "Altered or synthetic content" = Yes in YouTube Studio. Advertiser-friendly: no gore, abuse or dangerous instructions.
- Upload uses OAuth refresh tokens per channel (`youtube_auth.py`). The Google Cloud consent screen must be "In production", otherwise the login expires every 7 days.

### What the Bink channel's own numbers say (read 2026-12-13, 10 videos, 227 views, 1 subscriber; a small sample: hints, not proof)
- Four public videos got ZERO views (farming, lake, six children, a Voyager Short): YouTube showed them to almost nobody, so the title and thumbnail did not earn the first clicks. Impressions and CTR are NOT in the YouTube API: type them from YouTube Studio into the studio's Analytics page (each video row has an edit button).
- The best video (152 views) had an English title with a concrete event ("A Couple Survived Nearly Four Months at Sea Whale Hit") and a thumbnail with a number ("31 FOOT"), a visible danger (a whale hitting a boat), photo-real, no host. The weak ones had vague words ("Jheel se kya nikla?", "Ye zinda kaise hai?": "ye" points at nothing) and a calm scene with the host pointing.
- People leave early: long videos keep about 16% of the video (about 51 seconds watched). The first 30 seconds must show the payoff.
- Most views came from RELATED_VIDEO (73%), then Shorts; almost none from search or the home page.
- Rules that follow: the thumbnail words name ONE concrete thing or number the viewer can picture; the picture shows the danger or the strange thing itself, not a person pointing at it; the title says what happened, with a number or a name; Bink appears on a thumbnail only when he adds something.

### Bink AI channel (read 2026-12-13 after the login was reconnected: 11 videos, 396 views, 2 subscribers)
- One video holds almost everything: "Voyager 1 Ab Kahan Hai? 1 Din Ka Message Delay" 350 views (thumbnail: Earth, a radio beam, the probe, "RADIO SIGNAL 24 GHANTE DELAY"). The other ten have 0 to 23 views. 240 of the views are tagged SUBSCRIBER on a channel with 2 subscribers (possible own or shared-device views): do not build rules on that one video alone.
- The old thumbnails ("Dil ka Secret!", "Dopamine ka Secret!" with the white mascot) are generic and got 1 to 6 views. The newer ones are concrete and loud (980 C, 360 KG, 11x cardiac arrest) but still got 1 to 23 views in their first days: a strong thumbnail did not bring views by itself, so the packaging is only part of the problem (2 subscribers, no audience signal yet). Impressions and CTR from YouTube Studio are needed to separate "nobody was shown it" from "shown but not clicked".
- Two videos have a stray thumbnail problem worth fixing: one shows a censored (pixelated) figure, one is a blurry cave frame with tiny text.
- Retention is the same as on Bink: long videos keep about 14% (about 45 seconds).

## Prompt directives for any AI that writes a script
1. Hook in line 1. 2. 9 to 14 words per line, 55+ lines. 3. 4 to 7 pauses, about 1 line in 4 real footage or diagram. 4. One `!` reveal per section at most. 5. One style, era-correct pictures, one scene per picture. 6. Facts well established, source in the description. 7. Hindi in Devanagari (English words written in Devanagari).
