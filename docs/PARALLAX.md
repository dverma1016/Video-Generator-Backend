# Parallax engine (2.5D depth camera)

> Engine only. Planner, script syntax, plates, config and UI: [PARALLAX_WORKFLOW.md](PARALLAX_WORKFLOW.md).

Written so another AI/engineer can understand the whole feature. Free, runs locally (CPU), no API key.

## 1. Idea
A still picture is cut into 6 depth layers (Depth Anything V2 Small → guided filter → 1-D k-means). Hidden areas behind near layers are inpainted (`cv2.inpaint`). Layers move rigidly (affine) by their depth, composited far→near. This is the standard 2.5D layered-animation technique (as in After Effects "parallax for 2D/anime"). Note: reference YouTube videos given by the user could not be watched (only titles were readable); design follows the standard technique.

## 2. Everything else
Which pictures get depth, the camera moves (`truck`, `arc`, `dolly_in`, `dolly_out`, `rise`, `drift`), dust/embers, script syntax (`|| parallax:`, `|| layers:`), PNG plates, config, API and UI are documented only in `PARALLAX_WORKFLOW.md` (kept current). Code: `app/services/parallax.py` (engine: `make_depth`, `analyze`, `render`), `parallax_plan.py` (planner), `video_editor.py` (`Shot.parallax*`).

## 3. Limits
Needs `torch` (CPU), `transformers`, `opencv`, `numpy` in the venv (install with `python -m pip`); the first depth run downloads the model (~hundreds of MB). Cost ≈ 0.1–0.25 s/frame at 1080x1920 plus ~3–18 s depth per candidate picture; 2K long-video render time not yet measured. Score threshold is calibrated on one project only — adjust `THRESHOLD` if too many/few pictures are chosen. Generated pictures that are collages/triptychs (seen in Short 2026-12-08_001 beat 1) are an image-generation issue, not parallax.
