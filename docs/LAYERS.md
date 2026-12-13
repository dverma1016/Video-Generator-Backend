# Layer-by-layer scenes (`services/layer_studio.py`)

Goal: anime parallax from real, separate layers instead of guessed depth. Status: **wired into the pipeline for the Bink channel (2026-12-13); the Bink AI channel (clay) is NOT affected, by the owner's choice.** Not yet run end to end on a real video (the free daily picture quota was used up by the tests): do that first thing after the reset.

## Decisions (owner, 2026-12-13)
- Bink channel look = anime, made with Cloudflare `flux-1-schnell` (about 100 neurons a picture, so about 90 pictures a day on the free 10,000 neurons; resets 00:00 UTC = 05:30 India). Phoenix looks best but costs 2,300-3,400 neurons (3-4 pictures a day): rejected for quota. Bink AI keeps clay on flux-2-klein.
- Free tools only. No new API key. `rembg` + `onnxruntime` (local, `isnet-anime`, about 176 MB downloaded once) are the only additions.

## How a scene is made (`make_scene`) - as many layers as the scene needs (2 to 8)
1. `decompose` (LLM, free providers) splits the beat into `Plan`: `background` (place only, no people), `figures` (0 to 3 separate figures/objects, each with `what`, `side`, `size`, `depth`) and `near` (0 to 2 of "grass" / "branch"). A pure landscape has no figure; a crowded scene has three at different depths.
2. **background.png**: schnell picture of the empty place (1024x1024, cropped to 16:9, upscaled to 1920x1080, light unsharp).
3. **figure_N.png**: each figure drawn alone on white, cut out with rembg, colour pulled 30% towards the background, soft contact shadow baked into the alpha, placed at its own depth (farther = smaller and higher up the ground). A cut-out that kept a box of painted background (`has_box_edge`) is drawn again, up to 3 tries, else that figure is skipped.
4. **near_N.png**: drawn in code (`grass_layer`, `branch_layer`): tapered dark grass blades along the bottom edge, a leafy branch from a top corner; colour from the scene's own darkest pixels warmed towards its overall colour; blurred. A generated foreground was tried and dropped (the model paints its own sky behind a "silhouette").
5. Writes `<project>/parallax/beat_NNN/` the plates, `layers.json` (file, name, depth of every plate, far to near; read by `parallax_plan.plate_manifest`, up to 8 plates) and `plan.json`, plus the composite `<project>/images/beat_NNN.jpg`. `parallax.authored_layers` renders from the plates (depths from `layers.json`; the old three fixed names background/midground/foreground with depths 0.05/0.48/0.92 still work when there is no `layers.json`).
6. The first figure is drawn by the normal picture model WITH reference pictures when the scene has Bink or story people (`explainer._ReferenceFigure`); Bink is always the first figure of a scene he is in.

## Test results (output/layer_tests, scratch)
- Backgrounds from schnell: very good anime scenery.
- Person cut-outs (farmer, woman with wheat): clean edges, style matches.
- Rendered clip (`truck`, 5 s): background +21 px, far figure +11, middle +3, near figure -7, near grass about -21 = real layered parallax with 6 layers.
- Known limits: schnell returns 1024x1024 only (crop + upscale, so 16:9 loses 44% of the height, softer than native 2K); no reference images, so Bink's face can differ between scenes; the planner invents a "subject" for landscapes unless told to leave it empty; the branch layer is sparse; the person is lit independently of the background.

## Where it hooks in
- `explainer.layered_scenes(project_id)`: project state `layered_scenes` if set, else `EXPLAINER_LAYERED_SCENES` (default true) and channel `bink`. Tests switch it off (`tests/conftest.py`).
- `explainer.stage_images` -> `work()`: for a wide slot (not the derived close shot) of a layered project it calls `explainer.make_layered_picture` instead of the old single-picture call. The figure is drawn by the normal picture model WITH the reference pictures (Bink's pose, the cast sheets) via `_ReferenceFigure`, then cut out, so Bink and the story's people keep their faces; the place is drawn by schnell. A scene with no clear figure is only place + grass.
- A flagged figure (safety filter) falls back to the place alone. Quota exhaustion pauses the video like any picture and goes on after 05:30 India.
- Plates are removed when a picture is regenerated, replaced by an upload, or stood in by a neighbour (`explainer.drop_plates`); `make_scene` also clears old plates first.
- Plates make the beat a forced parallax beat (`parallax_plan.plan`), so every layered scene gets the depth camera.
- API: the script's beats carry `layers` ([{id, name, depth, version}] far to near); `GET /projects/{id}/layers/{number}/{name}?w=` serves one layer PNG. Frontend: `components/workspace/LayerStrip.tsx` (an "N layers" fold-out under each picture with every layer, its name and depth, on a checkerboard; click opens full size).
- Quota: about 100 neurons per picture, so a scene costs about 100 (place only) to 400 (3 figures); up to 20 Cloudflare accounts (`CLOUDFLARE_ACCOUNT_ID_2` ...) rotate through `keypool` inside the server, so the daily limit is per account. Scripts run outside the server do NOT rotate (call `keypool.install()` first); the quota page counts schnell pictures too.
- `rembg` and `onnxruntime` are in `requirements.txt` (the 176 MB isnet-anime model downloads on first use).

## Strict picture check on layered scenes
`explainer.check_items` adds `picture_check.LAYERED_NOTE` to every beat that has layers (the grass and the blurred branch are on purpose) and the strict prompt has one more rule: `pasted figure` (a visible rectangle/halo around a figure, floating, hard straight edge, wrong scale). Tested 2026-12-13 on three good composites (all passed, including grass and branch) and one with a pasted rectangle of sky behind a figure (flagged `pasted figure`). Not yet run inside a real project run.

## Next (not done)
1. Run a real project end to end after the quota reset; watch the strict picture check on composites (it may flag a pasted-looking figure; if so tune the check text, not the layers).
2. Tune: planner leaves landscapes without a subject, denser branch, a midground slice from the background for houses/trees, lighting match of the figure.
3. Close shots (`second_pictures`) are still made the old way from the composite; layers are for the wide scene only.
