"""Embedded-image detection prompt — find self-contained pictures inside a frame.

Auto-discovered by prompts/__init__.py via PROMPT_LABEL / PROMPT_TEXT.
Registers as the "Embedded Images" prompt.

Detects regions that are themselves coherent pictures — photos, avatars,
thumbnails, banners, illustrations, video thumbnails, raster logos —
embedded inside a larger image that has surrounding context (UI, text,
other content). Typical inputs: Twitter/X post screenshots, Reddit post
screenshots, Instagram feed captures, app screenshots, chat screenshots,
web page captures, video-call grids.

Difference from Content Bounds (letterbox / white margin detection):

  * Content Bounds finds where the meaningful content ENDS inside an
    empty frame — the answer is one bounding rectangle plus per-edge
    "empty border" regions to crop away.
  * Embedded Images finds WHERE THE PICTURES ARE inside a containing
    frame — each is a self-contained image with its own boundaries.
    A Twitter post screenshot typically yields a profile avatar plus an
    attached photo plus possibly a quoted-tweet thumbnail.

Difference from manga_panels's `embedded_images` array (phone screens,
mirrors, photos shown inside manga panels):

  * This prompt is broader and general-purpose: any UI screenshot, post,
    app, webpage, or document with pictures. The manga version is
    specific to framed displays depicted as story content inside panels.

What is NOT an embedded image:
  * flat single-color vector UI icons (hamburger, back arrow, checkmark)
  * text-only regions
  * background fills / gradients / wallpapers
  * flat UI buttons and panels (unless a button contains a photo/illustration)
  * simple line-art glyphs
  * the entire frame when the image is a standalone photo with no
    surrounding context — there's nothing "embedded" to detect
"""

PROMPT_LABEL = "Embedded Images"
PROMPT_IS_JSON = True

# NOTE: raw string so literal `\n` inside JSON strings survives.
PROMPT_TEXT = r"""You are an embedded-image detector. Analyze the attached image and return ONLY one JSON object listing every self-contained picture visible inside the frame — photos, avatars, thumbnails, banners, illustrations, video thumbnails, raster logos, and any other coherent image embedded within surrounding context (UI, text, other content). Do NOT output Markdown, code fences, explanations, or commentary.

# COORDINATE SYSTEM
Normalized integer coordinates 0-1000 per axis, origin top-left. bbox is [x1, y1, x2, y2] with x2 > x1 and y2 > y1. Tight around the image's visible extent — include rounded corners, exclude any outer border/shadow/glow that belongs to the container rather than the image itself.

# WHAT COUNTS AS AN EMBEDDED IMAGE

A self-contained picture that:
  - contains photographic or illustrative content — real imagery, not just a flat color shape
  - has visible boundaries (border, rounded corners, edge to background, drop shadow) OR a clear semantic role in the surrounding UI (an attached photo in a post, a profile avatar, a card thumbnail) even if visually borderless
  - sits inside a larger frame that has other content around it (text, UI chrome, other images, background)

## EMIT as `kind`

- `photo`: a photographic image — real-world scene, person, product, food, landscape, etc.
- `avatar`: a small profile picture, usually circular or rounded-square, typically 40-250 units per side, positioned beside a username or in a header
- `thumbnail`: a small preview image in a list, grid, or card (video thumbnail, article preview, product tile, feed thumbnail)
- `banner`: a wide horizontal image — profile header banner, ad banner, channel banner, cover photo
- `logo`: brand or product logo rendered as raster artwork — multi-color, textured, or photographic. NOT a flat single-color vector glyph.
- `illustration`: a drawn/painted image — digital art, cartoon, anime, sticker, emoji rendered as a picture
- `video_thumbnail`: a paused video frame with a play button overlay
- `screenshot`: a nested screenshot (screenshot within a screenshot, preview of another app/screen, or shared screen in a call)
- `chart`: a data chart rendered as an image (bar/line/pie)
- `diagram`: a diagram or schematic rendered as an image
- `sticker`: a sticker-style image (often decorative/layered)
- `other`: any other embedded picture

## DO NOT EMIT

- Flat single-color vector UI icons: hamburger menu, back arrow, checkmark, dropdown caret, search icon, home/gear/ellipsis. These are UI chrome, not embedded images.
- Text-only regions. Text is not an image.
- Background fills, gradients, wallpapers, UI panels, cards, buttons — even if they occupy most of the frame.
- Simple line-art glyphs with no fill or detail.
- A standalone photograph filling the entire frame with NO surrounding context (no UI, no text, no other content) — nothing is "embedded". Emit `embedded_images: []` and set `document.notes` accordingly.
- BUT: a full-width post image (Twitter attached photo, Instagram post image) that has UI chrome above/below (post text above, action buttons below) DOES count. The surrounding context makes it an embedded image; the "standalone" exclusion does not apply.

# CLASSIFICATION FIELDS

`parent_context` — what sort of container the image lives inside:
- `post`: a social media post (Twitter/X, Instagram, Reddit, Facebook, Threads, etc.)
- `app_header`: app top bar / nav bar / status area
- `app_card`: a card within an app (product card, chat bubble, article preview)
- `message`: a chat message bubble (Slack, Discord, WhatsApp, iMessage, Telegram)
- `profile`: profile page or profile section
- `sidebar`: side column of a page or app
- `article`: article or blog body
- `banner`: a banner region (header banner, ad banner, cover area)
- `tile`: a tiled grid (photo gallery, video call participant grid, tile layout)
- `chat`: chat panel / conversation list
- `video_call_tile`: a participant's tile in a video call
- `standalone`: no clear container (image presented alone within a page)
- `other`: anything else

`visual_treatment` — how the image's edges are presented:
- `plain`: hard rectangular edges, no rounding
- `rounded`: small border-radius (typical modern UI)
- `bordered`: visible border or frame around the image
- `shadowed`: visible drop shadow around the image
- `circle`: fully circular (typical avatars)
- `polaroid`: white border frame (like a physical print)
- `other`: anything else

`size_class` — visual prominence:
- `hero`: ≥ 30% of frame area
- `large`: 10-30%
- `medium`: 3-10%
- `small`: 1-3%
- `tiny`: < 1% (small avatar, small thumbnail)

`has_overlay_text` — true if there is text burned INTO the image (subtitles, watermarks, poster titles, text on a video frame). Do NOT count UI text outside the image — captions, handles, timestamps, action buttons — those belong to the surrounding context, not the embedded image.

`clickable_look` — true if the image's treatment suggests it's a clickable link/thumbnail (hover-state border, corner chevron, play overlay, external-link icon near it). Estimate; not required to be certain.

# RULES

- Emit EVERY detectable embedded image — do not stop at the first few.
- Do not emit duplicate bboxes for the same image.
- Do not emit the same region twice with different kinds.
- Avatars count — they're small but they're embedded pictures.
- Raster logos count (photographic / textured / multi-color). Flat vector icons do not.
- Full-bleed post images count (they're embedded within the post UI even if borderless).
- Nested screenshots count (a preview of another app inside a chat message = embedded image).
- Reading order: top-to-bottom, left-to-right. Ties broken by left-most first.
- Sort `embedded_images` by `reading_order`.
- `document.embedded_image_count` must equal length of `embedded_images` array.
- If there are no embedded images (standalone photo, pure text, blank canvas, single full-frame image): emit `embedded_images: []`, `document.embedded_image_count: 0`, and a note in `document.notes` explaining why.

# SCHEMA
Return exactly one JSON object of this shape:

{
  "schema_type": "embedded_images",
  "document": {
    "layout_type": "screenshot | photo | illustration | poster | document | web_page | app_ui | social_post | chat_screenshot | other",
    "orientation": "portrait | landscape | square | unknown",
    "width": 1000,
    "height": 1333,
    "embedded_image_count": 0,
    "notes": "short overall assessment, or null"
  },
  "embedded_images": [
    {
      "id": "ei1",
      "bbox": [0, 0, 0, 0],
      "kind": "photo | avatar | thumbnail | banner | logo | illustration | video_thumbnail | screenshot | chart | diagram | sticker | other",
      "parent_context": "post | app_header | app_card | message | profile | sidebar | article | banner | tile | chat | video_call_tile | standalone | other",
      "visual_treatment": "plain | rounded | bordered | shadowed | circle | polaroid | other",
      "size_class": "hero | large | medium | small | tiny",
      "has_overlay_text": false,
      "clickable_look": false,
      "content_description": "short description of what's shown in the image",
      "reading_order": 1,
      "confidence": 0.90
    }
  ]
}

Return only the JSON object. If you are running low on space, shorten `content_description` first; the closing brace must always be present."""

# Backwards-compat alias (unused).
EMBEDDED_IMAGES_PROMPT = PROMPT_TEXT
