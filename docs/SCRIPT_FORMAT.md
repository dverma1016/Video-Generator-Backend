# Writing a script for the studio ("Use my own script")

Long videos and Shorts use **one and the same format**. Only the `FORMAT:` line differs (`long` or `short`). Without it, the page you paste on decides.

The studio keeps the narration **exactly as written**. It adds the pictures, the voice direction, the music, the sounds and the render. So the script itself has to be right: the story, the facts and the dialogues.

## The format

```
TITLE: दो एटम बम, एक ज़िंदगी                    <- required: the video's title idea (any language, at most 70 characters)
FORMAT: short                                   <- short (9:16, 30 seconds to 3 minutes) or long (16:9, 3 to 15 minutes)
HOOK_TITLE: मौत दो बार आई                       <- optional: the big words at the top of a Short (2 to 5 words)
TITLE_HINDI: ...                                <- optional
MOOD: dark                                      <- optional: calm, light, dark, horror or epic (the music of the whole video)
SETTING: Japan in August 1945: Hiroshima and Nagasaki, shipyards, crowded trains and burnt streets
                                                <- optional but strongly advised: ONE English sentence about the place, era and look of the pictures
HEALTH: no                                      <- optional: yes when the topic is the body, health or food

CHARACTERS:                                     <- optional but strongly advised: every person who is SEEN in the story
- यामागुची = Tsutomu Yamaguchi | male | adult | a 29-year-old Japanese ship engineer, short black hair, thin face, round glasses, grey 1940s work shirt and dark trousers
- पत्नी = Hisako Yamaguchi | female | young | a young Japanese woman in a plain 1940s kimono, hair tied back

## Hook | mood=dark
! एक इंसान ने दो एटम बम हमले झेले, और फिर भी बच गया। || picture: a lone burnt engineer in a ruined street, two mushroom clouds far behind || voice: stunned, low
नाम था त्सुतोमु यामागुची, उनतीस साल के जापानी शिप इंजीनियर।

## Hiroshima | mood=dark
यामागुची: बस एक दिन और, फिर मैं घर लौट जाऊँगा। || voice: tired but hopeful
सुबह सवा आठ बजे आसमान भयानक सफेद रोशनी से चमक उठा।
...
```

### Header lines (at the top, before the first `##`)

| Line | Needed | What it does |
|---|---|---|
| `TITLE:` | yes | The title idea. The publishing kit writes the final YouTube titles from it. |
| `FORMAT:` | advised | `short` or `long`. Missing: the page you paste on decides. |
| `HOOK_TITLE:` | Shorts | The big words on top of a Short for the whole video. |
| `TITLE_HINDI:` | no | The same title in Hindi. |
| `MOOD:` | no | The music of the whole video (each section can change it). |
| `SETTING:` | advised | One English sentence: country, era, kinds of places, colour mood. The pictures follow it. |
| `HEALTH:` | no | `yes` for body, health or food topics (adds the safe wording checks). |
| `CHARACTERS:` | advised | The people of the story, one per line (see below). |

### Optional Publish copy

Add these headers above the first section to supply the project's publishing copy. Include all four required fields together: `PUBLISH_TITLE` (up to 100 characters), `PUBLISH_DESCRIPTION` (use literal `\n` for a line break), `THUMBNAIL_TEXT` (the exact overlay), and `THUMBNAIL_SCENE` (the composition to draw). Use comma-separated `PUBLISH_TAGS` and `PUBLISH_HASHTAGS` for the optional lists. The publishing kit uses these fields when it prepares the copy and external thumbnail prompt.

### Characters (one line each, starting with `-`)

```
- name as written in the narration = English name | male or female | child, young, adult or old | the look
```

- The **look** is one fixed description in English: age, nationality that fits the story, face, hair, build, clothes with colours and era. 20 to 40 words, no actions, no feelings.
- Every listed person gets a character sheet picture (from the bigger picture model), and that sheet is used in every picture they are in, so they look the same in the whole video.
- Write the name on the left exactly as the narration writes it (for example `यामागुची`), so the studio finds every line they are in.

### Objects (one line each, starting with `-`)

A machine, spacecraft, building or animal that is seen again and again (Voyager, the Titanic, the Taj Mahal) gets one fixed, correct look:

```
OBJECTS:
- वॉयजर = Voyager 1 | spacecraft | a large white dish antenna on a ten-sided silver body, a long thin boom, three cylinder power generators on another boom; no wings, no solar panels | photo: nasa:PIA14111
```

- `name as written in the narration = English name | kind | the look | photo: ...`
- `photo:` is optional but makes it exact: `nasa:<id>` (a NASA image id from images.nasa.gov, free to use), a web address of a picture you may use, or a file on your computer.
- The studio draws an object model sheet (four views) from the photo, sends it with every picture that shows the object, and the picture check compares every picture with it.

### Sections

- `## Heading | mood=dark` starts a section. The mood after `|` is optional (calm, light, dark, horror, epic); the music changes with it.
- Headings are optional. Without them a Short is split into Hook (first two lines), Story and Ending, and a long video into parts of 8 lines.
- A Short has 2 to 4 sections, a long video 6 to 9.

### Lines (one line = one beat = one picture)

- **Short:** 7 to 11 words a line, about 4 seconds. 30 seconds is about 7 lines, 60 seconds about 14, 3 minutes about 40.
- **Long:** 9 to 14 words a line, about 6 to 7 seconds. A 6 minute video has about 55 lines.
- `! line` - the single biggest reveal of its section (at most one per section, never the first line).
- `Name: line` - a character says it, in that character's own voice (for example `यामागुची: ...`). `Narrator:` or no name is the narrator.
- `|| picture: ...` - optional, in English: exactly what this line's picture must show. The studio only adds the details (light, era, composition).
- `|| voice: ...` - optional, in English: how this line is spoken (for example `a frightened whisper`, `stunned, low`, `warm and proud`). Use it only where the feeling matters; the other lines get a calm, natural voice.
- Bullets (`-`) and numbering (`1.`) in front of a line are ignored. A line longer than 30 words is cut at its sentence ends.

## Language (this is what the voice reads)

- Spoken Hindi in **Devanagari**, the way a clever friend tells it. English words people really say are written in Devanagari too (ब्रेन, फ़ीलिंग, रिसर्च, स्ट्रेस), roughly one word in five or six. No Roman letters in the narration, no emojis.
- **Every sentence is complete**, with its helping verb (है, हैं, था, रहा है).
- Numbers and years are written the way they are said ("उन्नीस सौ पैंतालीस", "सवा आठ बजे", "तीस प्रतिशत"), not as digits.
- No heavy textbook words when an everyday word exists.

## Story

- Open with the most surprising moment or question (a Short in the first two seconds), promise the answer, give it at the end (an open loop).
- Every line moves the story; no filler ("इस वीडियो में हम..."), no repeating.
- Show moments, not lists: who, where, what they see and feel.

## Pictures

The `|| picture:` notes and the studio's own pictures follow these rules: one real moment that a camera could film, with place, era, light, weather and people that fit the story's country and time. Never a timeline, map with pins, calendar, chart, infographic or anything with written words or numbers.

## Facts and YouTube monetisation

- Only well-established facts. Where something is debated say so ("रिसर्चर मानते हैं", "यह अभी पक्का नहीं है"). Never invent numbers, studies, names or quotes.
- No medical advice, diagnosis or cure claims; nothing sexual, graphic, violent, hateful or shocking; no insulting real people; no promoting brands.

## Older scripts

Older scripts still work: a Short written with `SCRIPT:` and `Narrator:` lines, and a long script with only `##` sections.

## What happens next

You paste the text under "Use my own script" (Short videos or Long videos page). The studio checks it (and tells you what to change if something is wrong), plans a picture for every line, and then runs the usual steps with your approval at each one: script, pictures, voice, render.

## Depth direction per line: `|| parallax: ...`
Add after a line, like `|| picture:`. `off` disables depth for the beat, `on` requests depth with an automatic move, or name a move: `truck`, `arc`, `dolly_in`, `dolly_out`, `rise`, `drift`. Optionally use `|| layers: FG …; MG …; BG …` to describe the planes in the single scene keyframe. See [PARALLAX_WORKFLOW.md](PARALLAX_WORKFLOW.md) for examples and the separate PNG plate workflow.

## Pause and real footage per line
`|| pause: 2` silence before the line (0 to 4 seconds). `|| stock: ancient ruins` real video clip, `|| diagram: human heart` real diagram for that line (the writer's choice wins over the director's). A pasted long script under 5.5 minutes is refused: see `SCRIPT_BRIEF.md`.
