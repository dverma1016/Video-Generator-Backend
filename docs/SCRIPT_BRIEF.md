# Brief for whoever writes a LONG video script (give this to any AI or writer)

Goal: a script that holds a viewer for **6 to 8 minutes** and gives real value. The studio refuses a pasted long script shorter than 5.5 minutes
(`EXPLAINER_IMPORT_MIN_MINUTES`, default 5.5). Format details: `SCRIPT_FORMAT.md`.

## Size
- **55 to 70 lines** (one line = one beat = about 6.5 s of voice), **about 700 to 900 spoken Hindi words** in Devanagari. 28 lines is only 3 minutes: too short.
- A line is 9 to 14 words: one or two short sentences. No line over 30 words.

## Shape (6.5 minutes example)
| Time | Section | What it does |
|---|---|---|
| 0:00-0:30 | Hook | A question or a shocking true fact in the FIRST line, with its number or its name: the payoff, not the setup. NO greeting, no "today we will talk about", no introduction (both channels lose most viewers in the first minute: long videos keep about 15%). Mark the strongest line with `!`. The studio flags a greeting and flags a first 30 seconds (about 75 words) without a hook or reveal. |
| 0:30-1:30 | Why it matters | Put the viewer inside the situation. One small story or scene. |
| 1:30-4:30 | 3 to 4 body sections | Each section: one claim, one example, one surprise. Change the place or the time in every section. |
| 4:30-5:30 | The twist / the cost | The part most viewers did not know. Mark the biggest reveal with `!` at the start of its line. |
| 5:30-6:30 | Payoff | Answer the opening question. Tell the viewer what to think or do. A line that makes them want the next video. |

Rules: no repeated sentences; every 4 to 5 lines a new fact, number or turn; facts must be well established (add the source in PUBLISH_DESCRIPTION).

## Let the viewer breathe and look
- After a big fact or a reveal, add `|| pause: 2` (seconds, 0 to 4) to the NEXT line: the voice stops, the music rises, the viewer looks at the picture. Use it 4 to 7 times in a video, never twice in a row.

## Real footage and real diagrams (not only cartoons)
- About 1 line in 4 should show something real. Add `|| stock: 2-3 plain English words` (real video: "ancient ruins", "wheat field", "river valley") or `|| diagram: plain words` (a real drawing: "human heart", "plant life cycle").
- Never in the first 2 lines, never two lines in a row. Use only for places, nature, objects and anatomy that exist; not for story scenes or dialogue. If nothing is found, the studio falls back to a picture.

## Pictures and one style
- `|| picture: ...` describes the scene when it matters: place, era, objects, light, ONE scene only (no collage, no panels, no text). People wear clothes of the story's era.
- `|| parallax: off | on | truck | arc | dolly_in | dolly_out | rise | drift` and `|| layers: ...`: depth hints (see `PARALLAX.md`).

## Voice
- `|| voice: calm, serious` changes the feeling for that line only. The same narrator voice reads the whole video.

## Checklist before sending
1. 55+ lines? 2. Hook in line 1? 3. 4+ pauses? 4. 12+ `stock`/`diagram` lines? 5. One `!` reveal per section at most? 6. Hindi in Devanagari? 7. Title, thumbnail text and description lines present (PUBLISH_*)?
