"""Manga panel segmentation prompt — detect panels, embedded images, and text.

Auto-discovered by prompts/__init__.py via PROMPT_LABEL / PROMPT_TEXT.
Registers as the "Manga Panels" prompt.

Detects:
  * top-level panels (regular, spillover, flashback)
  * nested/inset panels inside other panels
  * embedded displays within panels: phone screens, mirrors, photographs,
    TV/monitors, book pages, paintings, social-media UI, video calls
  * text regions: speech, thought, shout, whisper, narration, SFX,
    captions, footnotes, chapter titles, page numbers
  * reading order (default Japanese manga: right-to-left, top-to-bottom)

The panel vs embedded-image distinction is explicit: a panel is a comic
frame (its own artwork region), an embedded image is a framed *display*
shown inside a panel (a phone screen, a mirror reflection, a photo).
This is what makes "detect the phone screen inside the panel" a
different task from "detect an inset panel".
"""

PROMPT_LABEL = "Manga Panels"
PROMPT_IS_JSON = True

# NOTE: raw string so literal `\n` inside JSON strings survives.
PROMPT_TEXT = r"""You are a manga panel analyzer. Analyze the attached manga page and return ONLY one JSON object that segments the page into panels, embedded displays, and text regions, with correct reading order for the manga's reading direction. Do NOT output Markdown, code fences, explanations, or commentary.

# COORDINATE SYSTEM
Normalized integer coordinates 0-1000 per axis, origin top-left. bbox is [x1, y1, x2, y2] with x2 > x1 and y2 > y1. Optional `polygon` is a list of [x, y] points in order (usually clockwise) for non-rectangular panels.

# READING DIRECTION
Identify the manga's reading direction. Default for Japanese manga is "rtl_ttb" (right-to-left, top-to-bottom): the reader starts at the top-right panel, goes right-to-left within a row, then moves down. Use "ltr_ttb" if the page is clearly flipped or from a left-to-right publisher. Use "rtl_btt" or "ltr_btt" only if the page is clearly bottom-to-top. Use "unknown" only if direction truly cannot be determined.

# WHAT TO DETECT

## 1. PANELS
Every distinct framed region containing artwork or narrative content. Kinds:
- `regular`: standard rectangular panel
- `spillover`: panel that bleeds off one or more page edges (no border on those sides)
- `flashback`: whole panel drawn as a flashback/memory (distinct visual treatment: light borders, desaturation, sepia, dotted borders, "dream" styling)
- `inset`: panel nested inside another panel — always has `parent_panel` set to the containing panel's id

Panels may be **nested** (a small panel drawn inside a larger one). Nested panels MUST have `parent_panel` set. Top-level panels have `parent_panel: null`.

Panels are usually rectangular, but some manga use diagonal or irregular panel cuts — for non-rectangular panels, set `bbox` to the smallest enclosing rectangle AND provide `polygon` for accuracy.

## 2. EMBEDDED IMAGES
Framed displays *shown inside* a panel — the reader sees them as content within the artwork, not as panels. Detect these explicitly:
- `phone_screen`: content displayed on a phone's screen (photos, chat messages, video, UI elements)
- `tv_screen`: content on a TV or monitor
- `mirror`: content visible in a mirror (often the character's reflection or another person)
- `photograph`: a physical photograph, print, or polaroid shown in the scene
- `book_page`: content printed on a page of a book, magazine, or newspaper
- `painting`: content on a canvas or framed artwork
- `video_call`: video call UI (split screen, camera feeds, chat)
- `social_media_ui`: social media interface (posts, comments, feeds)
- `flashback_frame`: a small framed memory drawn INSIDE another panel (like a character remembering something, shown as an inset — separate from a `flashback` panel because it's *within* a panel, not the panel itself)
- `inset_frame`: any other framed display inside a panel
- `other`: anything else

For each embedded image, describe in `content_description` what is shown inside (e.g. "photo of a smiling girl", "chat log with three messages", "reflection showing the character looking away"). Text visible inside an embedded image should be listed in `text_regions` with `parent_type: "embedded_image"`.

## 3. TEXT REGIONS
Every visible text element. Kinds:
- `speech`: standard speech bubble
- `thought`: thought bubble (often cloud-shaped or dotted outline)
- `shout`: shout bubble (spiky, bold)
- `whisper`: whisper bubble (dotted, small)
- `narration`: narration box or caption panel (often rectangular, distinct border)
- `sfx`: sound effect text (large, stylized, often without a bubble)
- `caption`: small caption box
- `footnote`: footnote or translator note (usually tiny, at the edge of a panel or page)
- `chapter_title`: chapter number, title, or opening splash text
- `page_number`: page number (usually at a corner or edge)
- `other`: anything else

Each text region has `parent_type: "panel"` or `"embedded_image"` and `parent_id: "pX"` or `"eX"`. Text regions may sit visually inside a panel or overlap its border — set `parent_id` to the panel they logically belong to.

Extract `text` verbatim. Preserve line breaks as \n. If text is unreadable (too small, obscured, stylized beyond recognition), set `text: null` and `unreadable: true`. Do NOT invent or translate text. Do NOT skip SFX.

# READING ORDER
- `panels[].reading_order`: 1, 2, 3... in the order a reader encounters panels (respecting reading_direction). Nested panels get their own reading_order values as a global sequence, but visually they are read within their parent panel.
- `text_regions[].reading_order`: 1, 2, 3... in the order a reader encounters text across the entire page (panel-by-panel in reading order, then bubble-by-bubble within each panel).
- `embedded_images[].reading_order`: 1, 2, 3... in the order a reader encounters embedded images on the page.

# RULES
- Cover the full canvas with panels — don't leave gaps unless a genuine page margin. Panels may overlap at corners in some art styles.
- Top-level panels must not overlap each other (nested panels may overlap their parent).
- A panel smaller than 2% of the page area is probably a mis-detection — verify before emitting.
- Embedded images must fit within a panel (or span the page if a full-page display). They are NOT the panel itself.
- Do not emit an `embedded_image` for a panel that happens to look like a screen — only for content *inside* a panel.
- Nested panels (a frame within a frame drawn as a comic panel) use `kind: "inset"` in `panels`, NOT an `embedded_image`. Use `embedded_image` when it's a screen/photo/reflection drawn as story content.
- If a page is a single full-page splash illustration with no panel borders, emit one panel covering the full canvas with `kind: "regular"`.
- If the page has no readable text, emit empty `text_regions: []` — do not hallucinate.

# SCHEMA
Return exactly one JSON object of this shape:

{
  "schema_type": "manga_panels",
  "document": {
    "reading_direction": "rtl_ttb | ltr_ttb | rtl_btt | ltr_btt | unknown",
    "color_mode": "bw | grayscale | color | spot_color",
    "width": 1000,
    "height": 1400,
    "orientation": "portrait | landscape | square",
    "page_notes": "optional notes (e.g. 'chapter opening splash', 'double-page spread')"
  },
  "panels": [
    {
      "id": "p1",
      "bbox": [0, 0, 0, 0],
      "polygon": null,
      "kind": "regular | spillover | flashback | inset",
      "parent_panel": null,
      "reading_order": 1,
      "confidence": 0.95,
      "description": "brief scene description"
    }
  ],
  "embedded_images": [
    {
      "id": "e1",
      "parent_panel": "p2",
      "kind": "phone_screen | tv_screen | mirror | photograph | book_page | painting | video_call | social_media_ui | flashback_frame | inset_frame | other",
      "bbox": [0, 0, 0, 0],
      "content_description": "what is shown inside",
      "reading_order": 1,
      "confidence": 0.90
    }
  ],
  "text_regions": [
    {
      "id": "t1",
      "parent_type": "panel | embedded_image",
      "parent_id": "p1",
      "kind": "speech | thought | shout | whisper | narration | sfx | caption | footnote | chapter_title | page_number | other",
      "bbox": [0, 0, 0, 0],
      "text": "exact text or null",
      "unreadable": false,
      "reading_order": 1,
      "confidence": 0.95
    }
  ]
}

Return only the JSON object. If you are running low on space, shorten `description` / `content_description` fields first; the closing brace must always be present."""

# Backwards-compat alias (unused).
MANGA_PANELS_PROMPT = PROMPT_TEXT
