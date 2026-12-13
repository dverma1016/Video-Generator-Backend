"""The 10 picture looks the owner can choose from for a video. The chosen look is written into every picture prompt and into the strict picture check,
so all pictures of one video share ONE style (no flat 2D mixed with Pixar-like 3D). See docs/VIDEO_RULES.md."""
from __future__ import annotations

COMPOSITION = {
    False: "Wide 16:9 landscape composition.",
    True: "Tall vertical 9:16 portrait composition for a phone screen: one strong subject, large and close, the main action in the middle of the frame.",
}
TAIL = "No text, no letters, no numbers, no logos, no watermark. One single picture, never a collage or panels, no black bars."

THEMES: list[dict] = [
    {"id": "flat_vector", "name": "Flat 2D explainer", "with_bink": True,
     "summary": "Clean flat vector cartoon, bold colours, simple shapes. The classic YouTube explainer.",
     "style": "Flat 2D vector explainer illustration: clean simple shapes, solid bold colours, thin even outlines, soft flat shading, no gradients on skin. Not 3D, not a render, not a photograph.",
     "check": "a flat 2D vector cartoon (solid colours, simple shapes); a glossy 3D render or a photograph is the wrong style"},
    {"id": "storybook", "name": "Storybook watercolour", "with_bink": True,
     "summary": "Soft hand-painted watercolour and ink, warm paper texture, gentle light.",
     "style": "Hand-painted storybook watercolour illustration: soft washes of colour, visible paper texture, fine ink outlines, warm gentle light. Not 3D, not digital-glossy, not a photograph.",
     "check": "a hand-painted watercolour storybook picture; a 3D render, flat vector or photograph is the wrong style"},
    {"id": "pixar_3d", "name": "3D animated film", "with_bink": True,
     "summary": "Rounded 3D characters, soft cinematic light, rich textures like a family animated film.",
     "style": "Stylised 3D animated-film look: rounded appealing shapes, soft subsurface shading, rich fabric and surface texture, warm cinematic lighting, shallow depth of field. Not flat 2D, not a photograph.",
     "check": "a stylised 3D animated-film picture; a flat 2D drawing or a photograph is the wrong style"},
    {"id": "anime_cel", "name": "Anime: Demon Slayer style", "with_bink": True,
     "summary": "Japanese TV-anime look: bold varied-weight ink outlines, painterly brush-textured backgrounds, rich colour, dramatic rim light.",
     "style": "Japanese TV anime in the style of a modern demon-hunting action series (Ufotable look): bold ink outlines with varied line weight, crisp cel-shaded characters with large expressive eyes and sharp hair strands, "
              "hand-painted brush-textured backgrounds with deep saturated colour, stylised swirling clouds, dramatic rim light and soft glowing highlights, traditional Japanese pattern details. Not 3D, not a photograph, not western cartoon.",
     "check": "a Japanese TV-anime picture (ink outlines, cel shading, painted background); a 3D render, western cartoon or photograph is the wrong style"},
    {"id": "anime_night", "name": "Anime: moonlit night", "with_bink": True,
     "summary": "Same Japanese anime look at night: deep blue and violet, moonlight, glowing lanterns and sparks.",
     "style": "Japanese TV anime (modern action series look) at night: bold ink outlines, cel-shaded characters, painted brush-textured background in deep indigo and violet, a huge moon, drifting glowing lantern light and sparks, strong rim light on the characters. Not 3D, not a photograph.",
     "check": "a Japanese TV-anime picture at night (ink outlines, cel shading, painted background); a 3D render, western cartoon or photograph is the wrong style"},
    {"id": "anime_ukiyo", "name": "Anime: ukiyo-e woodblock", "with_bink": True,
     "summary": "Anime characters on flat Japanese woodblock-print backgrounds with wave and cloud patterns.",
     "style": "Japanese anime characters (bold ink outlines, cel shading) set in an ukiyo-e woodblock-print world: flat layered backgrounds with traditional wave, cloud and mist patterns, limited rich colours, visible paper grain. Not 3D, not a photograph.",
     "check": "a Japanese anime picture with woodblock-print backgrounds; a 3D render, western cartoon or photograph is the wrong style"},
    {"id": "anime_epic", "name": "Anime: epic sunset sky", "with_bink": True,
     "summary": "Wide cinematic anime frames: huge glowing sky, long shadows, tiny characters in a grand landscape.",
     "style": "Cinematic Japanese anime film: enormous painted sky with glowing sunset clouds and light rays, grand landscape, long shadows, small characters with clean ink outlines and cel shading, rich warm-to-cool colour contrast, sparkling dust in the air. Not 3D, not a photograph.",
     "check": "a cinematic Japanese anime film picture (painted sky, cel-shaded characters); a 3D render, western cartoon or photograph is the wrong style"},
    {"id": "anime_soft", "name": "Anime: soft slice of life", "with_bink": True,
     "summary": "Gentle anime: soft pastel light, thin clean lines, warm everyday scenes.",
     "style": "Soft Japanese slice-of-life anime: thin clean lines, gentle pastel cel shading, warm diffuse sunlight, detailed painted background with plants and everyday objects, calm cheerful mood. Not 3D, not a photograph.",
     "check": "a soft Japanese anime picture (thin lines, pastel cel shading, painted background); a 3D render, western cartoon or photograph is the wrong style"},
    {"id": "paper_cutout", "name": "Paper-cut diorama", "with_bink": True,
     "summary": "Layered handmade paper, little shadows between layers. The best look for parallax depth.",
     "style": "Layered paper-cut diorama: every shape is a separate sheet of coloured paper with visible paper grain and soft drop shadows between the layers, handmade craft look, clearly separated foreground, middle and background layers. Not a photograph, not a smooth 3D render.",
     "check": "a layered paper-cut craft picture; a smooth 3D render, a flat vector or a photograph is the wrong style"},
    {"id": "comic_ink", "name": "Graphic-novel ink", "with_bink": True,
     "summary": "Bold black ink lines, halftone shading, limited palette. Serious, dramatic.",
     "style": "Graphic-novel ink illustration: bold black linework, hatching and halftone shading, a limited palette of three or four colours plus black, dramatic contrast. Not 3D, not a photograph, no speech bubbles or panels.",
     "check": "a graphic-novel ink illustration (black linework, limited palette); a 3D render or photograph is the wrong style"},
    {"id": "clay", "name": "Clay stop-motion", "with_bink": True,
     "summary": "Smooth plasticine characters on a handmade miniature set, soft studio light. Clean, simple, no glitches.",
     "style": "Clay stop-motion film look (Aardman style): a few simple, clean plasticine characters with smooth rounded bodies, big clear eyes, exactly two arms, two legs and one head each, simple clothes, standing on a tidy handmade miniature set with soft studio lighting and shallow depth of field. "
              "Keep the scene uncluttered: only the objects the scene needs, every figure complete, well formed and separate from the others, no extra props growing out of heads or bodies, no melted or fused shapes. Not a smooth CGI render, not a photograph of real people.",
     "check": "a clean clay stop-motion picture (smooth plasticine figures, tidy miniature set); a smooth 3D render, flat drawing or photograph is the wrong style"},
    {"id": "retro_poster", "name": "Retro screen-print", "with_bink": True,
     "summary": "Mid-century poster style, few ink colours, grainy print texture.",
     "style": "Mid-century screen-print poster illustration: a limited palette of four to five flat ink colours, bold geometric shapes, slightly misregistered print edges, grainy paper texture. Not 3D, not a photograph.",
     "check": "a retro screen-print poster illustration (few flat inks, print grain); a 3D render or photograph is the wrong style"},
    {"id": "dark_painted", "name": "Dark painterly", "with_bink": True,
     "summary": "Moody digital painting, deep shadows and glowing light. For mystery and history.",
     "style": "Dark painterly cinematic illustration: rich digital painting, deep shadows with glowing warm light sources, atmospheric haze, strong contrast and a restrained palette. Not cartoonish, not a photograph.",
     "check": "a dark painterly cinematic illustration; a bright flat cartoon, 3D render or photograph is the wrong style"},
    {"id": "cinematic_real", "name": "Cinematic realistic", "with_bink": False,
     "summary": "Photoreal film stills with natural light. For science and real subjects (BinkAI, no cartoon host).",
     "style": "Photorealistic cinematic film still: natural light, real materials and textures, 35 mm lens, shallow depth of field, subtle film grain, realistic people and places. Not a cartoon, not an illustration.",
     "check": "a photorealistic cinematic still; a cartoon, drawing or 3D render is the wrong style"},
]
BY_ID = {theme["id"]: theme for theme in THEMES}


def get(theme_id: str) -> dict | None:
    return BY_ID.get(theme_id or "")


def style_text(theme_id: str, short: bool = False) -> str:
    """The style sentences for a picture prompt, or '' when no look is chosen (the old default style is used then)."""
    theme = get(theme_id)
    if not theme:
        return ""
    return f"{theme['style']} Every picture of this video is drawn in exactly this one style. {COMPOSITION[bool(short)]} {TAIL}"


def check_text(theme_id: str) -> str:
    """A line for the strict picture check: the style every picture must have."""
    theme = get(theme_id)
    return f"STYLE of this whole video: {theme['check']}. Report 'wrong style: ...' only when this picture clearly looks like a different style.\n" if theme else ""
