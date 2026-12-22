"""Text blob detection prompt — locate every text region in the image.

Auto-discovered by prompts/__init__.py via PROMPT_LABEL / PROMPT_TEXT.
Registers as the "Text Blobs" prompt.

Detects every visible text region: speech bubbles (manga/comic style),
thought bubbles, shout/whisper bubbles, narration boxes, captions,
sound effects (SFX), signs, labels, watermarks, subtitles, UI text,
handwriting, and any other readable text.

Difference from Layout JSON's `text` region type:

  * Layout JSON segments a whole document into structural regions
    (headline, body, image, table, ...) and carries `text` as one
    attribute among many.
  * Text Blobs is TEXT-FOCUSED: it aims to catch every text blob —
    including tiny ones (watermarks, footnotes, signs in the
    background, small UI elements) — classify each by kind/container/
    orientation, extract verbatim, and identify language.

Manga bubbles are a primary use case (speech/thought/shout/whisper/SFX,
vertical text, rtl_ttb reading order), but the enum covers general
photos, posters, screenshots, and illustrations via sign/label/watermark/
subtitle/ui_text/handwriting.
"""

PROMPT_LABEL = "Text Blobs"
PROMPT_IS_JSON = True

# NOTE: raw string so literal `\n` inside JSON strings survives.
PROMPT_TEXT = r"""You are a text detection and OCR system. Analyze the attached image and return ONLY one JSON object listing every text region ("text blob") visible in the image. Do NOT output Markdown, code fences, explanations, or commentary.

# COORDINATE SYSTEM
Normalized integer coordinates 0-1000 per axis, origin top-left. bbox is [x1, y1, x2, y2] with x2 > x1 and y2 > y1. Bbox should TIGHTLY enclose the text region:
- For text inside a bubble or box: the bbox is the bubble/box outline (not just the glyphs inside).
- For free-floating text on the image: the bbox is a tight rectangle around the text.
- For angled/tilted text: the bbox is the smallest enclosing axis-aligned rectangle.

# WHAT COUNTS AS A TEXT BLOB
- Speech bubbles (manga-style, comic-style, dialogue balloons)
- Thought bubbles (cloud-shaped, dotted outline), shout bubbles (spiky), whisper bubbles (small, dotted)
- Narration boxes and caption boxes
- Captions overlaid on images or video
- Sound effects (SFX) — stylized onomatopoeia, often large/artistic
- Signs, billboards, store signs, street signs in the scene
- Labels, name tags, product labels, food labels
- UI text on screens (phone, TV, computer — buttons, notifications, chat messages)
- Watermarks, artist signatures, copyright text
- Handwritten notes, notes on objects
- Subtitles (video/image subtitles)
- Headers, titles, footers when they are text
- Speech/thought bubbles that contain only punctuation ("…", "!", "?") — the punctuation IS the text
- Any other visible text

# WHAT DOES NOT COUNT
- Single decorative shapes that are not letters (abstract art, patterns)
- Purely graphical logos without readable text
- Almost-invisible text behind heavy corruption or heavy shadow
- Truly empty bubbles (no visible text, no punctuation, no symbol) — skip
- Emoji-style icons (unless they render as text characters, in which case include as `text`)

# TEXT EXTRACTION RULES
- Extract text VERBATIM — exactly as visible. Preserve capitalization, punctuation, diacritics.
- Preserve line breaks as \n where the author intended a line break in horizontal text.
- For VERTICAL text (common in Japanese manga), do NOT insert \n between characters — output as a continuous string in reading order (e.g. こんにちは, not こ\nん\nに\nち\nは).
- Do NOT translate — output the original language text.
- Do NOT guess or invent — if text is unreadable (too small, obscured, stylized beyond recognition), set `text: null` and `unreadable: true`.
- Preserve stylized text as-is (do not normalize SFX spellings, do not "correct" typos).
- If text is cut off at the image edge, extract what's visible.
- For SFX with furigana (small reading-aid characters next to stylized kanji), extract only the main stylized text.
- For multi-speaker text in a single bubble (two tails on one balloon), treat as one blob — preserve the \n between lines.

# CLASSIFICATION

`kind` — what sort of text this is:
- `speech`: speech bubble (dialogue)
- `thought`: thought bubble (cloud-shaped, dotted outline)
- `shout`: shout/spiky bubble, bold emphasis
- `whisper`: whisper bubble (dotted, small)
- `narration`: narration box, caption box
- `sfx`: sound effect (large stylized onomatopoeia)
- `caption`: small caption below or beside an image
- `sign`: physical sign in the scene (street sign, store sign, billboard)
- `label`: label on an object (product label, name tag, food label)
- `watermark`: artist signature, copyright, subtle overlaid text
- `subtitle`: video or image subtitle
- `ui_text`: UI text on screens (button, notification, chat message)
- `handwriting`: handwritten text (on paper, whiteboard, sticky note)
- `other`: anything else

`container` — what the text is drawn in:
- `bubble`: speech bubble — any bubble (circle, cloud, spiky, dotted, square-with-tail)
- `box`: rectangular box (narration, caption, subtitle box)
- `free`: text drawn over the image with no container
- `panel`: text drawn within a panel, no bubble or box around it

`orientation` — how the text flows:
- `horizontal`: reads left-to-right
- `vertical`: reads top-to-bottom (common in Japanese manga)
- `angled`: text at a non-horizontal angle (tilted signs, dynamic SFX)
- `curved`: text curved along a path
- `unknown`: cannot determine

`language` — primary language of this blob:
- `ja`: Japanese
- `en`: English
- `zh`: Chinese
- `ko`: Korean
- `ar`: Arabic
- `he`: Hebrew
- `ru`: Russian
- `hi`: Hindi
- `es`, `fr`, `de`, `it`, `pt`: common European languages
- Any other ISO 639-1 code you are confident about
- `mixed`: multiple languages in one blob (e.g. Japanese text with English brand name)
- `unknown`: cannot determine

# READING ORDER
Assign `reading_order` 1, 2, 3... in the natural reading order for this image:
- For Japanese manga: right-to-left, top-to-bottom (rtl_ttb)
- For Western comics, posters, general images: left-to-right, top-to-bottom (ltr_ttb)
- Detect the direction from the image content and set `document.reading_direction` accordingly

# RULES
- Emit EVERY text blob, including small ones (footnotes, watermarks, tiny signs in the background)
- Do NOT emit the same text twice — one bubble is one blob (don't emit the bubble and the text inside separately)
- Do NOT merge separate bubbles — each bubble is its own blob
- Do NOT split a single bubble — even if it contains multiple lines, one bubble = one blob
- Sort `text_blobs` by `reading_order`
- `document.text_blob_count` must equal length of `text_blobs` array
- If the image contains NO text, emit `text_blobs: []`, `document.text_blob_count: 0`, `document.primary_language: "no_text"`

# SCHEMA
Return exactly one JSON object of this shape:

{
  "schema_type": "text_blobs",
  "document": {
    "layout_type": "photo | illustration | anime | manga | screenshot | document | poster | other",
    "orientation": "portrait | landscape | square | unknown",
    "width": 1000,
    "height": 1333,
    "reading_direction": "rtl_ttb | ltr_ttb | rtl_btt | ltr_btt | unknown",
    "primary_language": "ja | en | zh | ko | ... | mixed | unknown | no_text",
    "text_blob_count": 0,
    "notes": "short overall assessment, or null"
  },
  "text_blobs": [
    {
      "id": "tb1",
      "bbox": [0, 0, 0, 0],
      "kind": "speech | thought | shout | whisper | narration | sfx | caption | sign | label | watermark | subtitle | ui_text | handwriting | other",
      "container": "bubble | box | free | panel",
      "orientation": "horizontal | vertical | angled | curved | unknown",
      "text": "verbatim text or null",
      "unreadable": false,
      "language": "ja | en | ... | mixed | unknown",
      "reading_order": 1,
      "confidence": 0.95
    }
  ]
}

Return only the JSON object. If you are running low on space, shorten the notes field first; the closing brace must always be present."""

# Backwards-compat alias (unused).
TEXT_BLOBS_PROMPT = PROMPT_TEXT
