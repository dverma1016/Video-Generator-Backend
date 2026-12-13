# Selective layered animation for Bink and Bink AI

## Editorial intent

Use 2.5D depth when a camera move reveals space, separates the subject from its surroundings, or gives a story beat a clear visual payoff. Use a hold, an ordinary 2D cut, or existing edit motion when the words or graphic are the focus. Stick-figure Shorts can use pose changes between beats, match cuts and looped framing without introducing depth to flat art.

### Reference review

Sampled frames from all five references. These are observations from those samples, not full transcriptions.

- [Animate – Parallax Scroll Comparison](https://www.youtube.com/watch?v=2z4OTRFuLP8) shows one landscape moving at a single speed and the layered version moving trees and ground more than the distant sky. Use a lateral truck when near and far landmarks can visibly separate.
- [Illustration of Parallax Scrolling](https://www.youtube.com/shorts/IsPfdl-hf74) shows a waterside game scene with separate near terrain and distant scenery. It is a useful example of clean silhouettes and continuous background artwork behind moving layers.
- [How To Create A Parallax Effect In Premiere Pro](https://www.youtube.com/watch?v=in3mueHd6wU) demonstrates keyframed placement/scale of a still mushroom composition. Relative movement matters more than adding a generic zoom to every shot.
- [Parallax Animation from Still Images](https://www.youtube.com/watch?v=rgD3zgHtgjI) explicitly describes extracting elements from still photos. The sampled city, birds and balloon shots use different visual anchors and move types. Select a move for the composition.
- [Parallax Effect For 2D Animation Anime Using After Effects](https://www.youtube.com/watch?v=4SlWWykmCRU) shows layer setup, side movement, forward dolly, and artwork larger than the viewing frame. The authored PNG input below corresponds to that layer workflow.

## Script format

Put visual directions after the spoken line. They do not go to TTS. Ordinary lines can omit both fields.

```text
घाटी के नीचे कहीं आग जल रही थी। || picture: wide Ice Age valley with a clean near ridge and distant sky || parallax: arc || layers: FG near ridge and grasses; MG camp and seated figures; BG valley and cloudy sky
उसके दाँत पर एक छोटा निशान था। || picture: macro shot of a puppy tooth on a museum tray || parallax: off
```

- `off` vetoes depth, including in All mode. Existing 2D motion can still apply. Choose `hold` in the edit plan for a locked shot.
- `on` explicitly requests depth and lets the planner choose the move. Explicit presets are `truck`, `arc`, `dolly_in`, `dolly_out`, `rise`, and `drift`.
- `layers` describes what goes on each plane. The studio's existing image provider generates one aligned keyframe with this composition. At render, selected shots are normally split into depth planes locally, with hidden pixels inpainted. The note by itself does not request extra image-provider calls or deliver three independently generated PNGs.
- Use `truck` for lateral separation, `arc` for a curved reveal, `dolly_in` for a slow discovery, `dolly_out` for context, `rise` for a vertical reveal, and `drift` for gentle displacement returning to its start. For a seamless loop, also choose matching compositions and avoid drifting particles in the loop shot.

## Separate background and transparent artwork

For a hero shot where estimated depth would cut through a person or create smeared edges, create these inputs with an image tool or compositor, using the same approved keyframe as reference for each plane. Keep layer edges and texture consistent. Use the full keyframe canvas for every export, even for small cutouts. Example for `images/beat_003.jpg`:

```text
parallax/beat_003/background.png   opaque clean plate, including behind the removed subject
parallax/beat_003/midground.png    optional RGBA cutout, e.g. camp and people
parallax/beat_003/foreground.png   optional RGBA cutout, e.g. the near ridge
```

At least one cutout is required. All are 8-bit PNGs of the keyframe's exact pixel dimensions, on the same canvas and in registration. Use real alpha and retain the subject's contact shadows where they logically belong. Generate or paint missing background behind foreground subjects. Composite the layers at their neutral positions and compare them to the keyframe before rendering. Avoid generating each plane from unrelated text-only prompts, which tends to change placement, palette, lighting, or perspective.

An authored set opts the scene into depth (unless it is off or stock/diagram). It bypasses the depth model. Invalid authored files fall back to inferred depth. If depth also fails, the editor renders normal 2D motion. Authored input is currently filesystem-based. This compositing path moves planes as rigid pieces; it does not animate body joints, lips, or full character performances.

## What changed in the app

- The original Create pipeline used `apply_parallax` on every non-stock shot. The explainer pipeline also admitted generic prompts and applied the same chosen beat move to all of its derived cuts. Both now use `parallax_plan.direct`, as does the vertical recut through `explainer.apply_depth`.
- `auto` defaults to 25% of all beats, rounded up. The planner screens for purposeful composition before model inference, excludes short automatic targets under 2.5s, skips graphic/flat and close-up shots, spaces automatic choices apart, and probes at most twice its remaining slot count. Explicit requests can exceed the cap. No automatic motion is added simply to meet the cap.
- Prompt screening recognizes natural depth cues such as a field seen through a doorway, buildings across a valley, and a town market. A wide scene with several distinct depth bands can now qualify even when its immediate foreground is small. A genuine close-up or graphic still stays flat. A layered establishing shot favors lateral/reveal movement over automatic impact zoom. Existing keyframes can be analyzed at render time and do not need to be regenerated to use parallax.
- `all` requests depth for each eligible primary still. Both modes use at most one shot per beat. Stock, diagrams, repeated punch-ins, and explicit `off` stay out of the depth compositor.
- Explicit camera choices are preserved. Automatic consecutive depth choices vary the move. Truck, rise, arc, dolly and drift now have different trajectories. Dust/embers require an appropriate visual cue. Both inferred and supplied planes use the same camera compositor.
- The project-wide toggle and Auto/All selector use the existing `/api/explainer/projects/{id}/parallax` endpoint. `EXPLAINER_PARALLAX_SHARE` controls Auto's cap; `EXPLAINER_PARALLAX_STRENGTH` controls movement amplitude. The render key incorporates motion and relevant input revisions. Replacing a keyframe also invalidates its cached depth map and assessment.
- The finished explainer reports how many scenes actually rendered with depth. A flat fallback is cached separately from a successful layer render, so the next render can retry depth.
- On existing completed videos the new edit takes effect on the next render. No existing project was automatically approved or re-rendered for this change. A running backend without hot reload must restart before serving the new code.

## Checks

`tests/test_parallax_plan.py` covers selective screening, explicit overrides, per-beat cuts, the PNG plate loader and script notes. The renderer was exercised with existing studio images in `output/parallax_motion_preview.mp4` (12 seconds, 480 × 854, 30 fps). The four three-second segments are hold, truck on the same shot, dolly in, and arc. First-to-last frame comparison confirmed the first segment stays still and the other three move. A separate FFmpeg smoke test rendered a clean background with a transparent foreground while depth inference was disabled.

### Farming video case study

In project `2026-12-10_003`, the original Auto run considered only two of 28 beats. Only beat 20 passed the depth threshold, resulting in a 3.47s dolly around 1:46 in a 2:39 video. The keyframes were already available and the layered dolly did render. The restrictive visual-prompt filter and a zoom-like move made depth easy to miss. The revised master isolates the doorway (2), wild grain (8), valley village (16), drought field (18), river (20), and market (23) for depth. The other cut timings, still assets, and original audio are reused.
