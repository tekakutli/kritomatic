"""Content-bounds detection prompt — find the real content in a bordered frame.

Auto-discovered by prompts/__init__.py via PROMPT_LABEL / PROMPT_TEXT.
Registers as the "Content Bounds" prompt.

Detects letterbox/pillarbox bars, white scan margins, solid-color frames,
transparent PNG edges, and other empty boundaries — then reports the
tightest rectangle that contains all meaningful content.

Distinction the prompt enforces:

  * A letterbox / white margin / scan edge / solid fill at the frame
    boundary is EMPTY — croppable.
  * A polaroid frame, intentional design border, poster margin, or
    comic-panel gutter is INTENTIONAL — part of the composition, not
    empty even if it is uniform-colored.

The prompt requires `croppable: false` and a note in `document.notes`
when the border is intentional, so consumers can trust `croppable` as
a hard gate for auto-cropping.
"""

PROMPT_LABEL = "Content Bounds"
PROMPT_IS_JSON = True

# NOTE: raw string so literal `\n` inside JSON strings survives.
PROMPT_TEXT = r"""You are a content-bounds detector. Analyze the attached image and return ONLY one JSON object that reports the tightest rectangle containing all meaningful content, together with a per-edge breakdown of any empty border regions to crop away. Do NOT output Markdown, code fences, explanations, or commentary.

# COORDINATE SYSTEM
Normalized integer coordinates 0-1000 per axis, origin top-left. bbox is [x1, y1, x2, y2] with x2 > x1 and y2 > y1. The canvas is [0, 0, 1000, 1000]. `content_bbox` is the tightest rectangle containing all meaningful content.

# WHAT COUNTS AS EMPTY (croppable)

- `letterbox`: black bars at the top and/or bottom of a video frame (typically uniform near-black #000000-#0f0f0f)
- `pillarbox`: black bars at the left and/or right (wide content in a narrow frame)
- `white_margin`: uniform white or near-white margins around a scanned page, document, or resized image
- `black_bar`: any uniform dark bar at an edge — same as letterbox/pillarbox but conceptually "a bar"
- `solid_color`: any other uniform color band at an edge (grey, colored, etc.)
- `transparent`: transparent pixels at the edge (PNG alpha) — visible as a uniform background if composited on white/black; treat as empty only if clearly transparent
- `scan_edge`: uneven scan/shadow artifacts at the very edge of a scanned page (often slightly off-white)
- `other`: any other clearly-empty boundary

EMPTY means: (a) uniform or near-uniform pixels, (b) concentrated at one or more frame edges, (c) clearly not part of the depicted content.

# WHAT DOES NOT COUNT AS EMPTY (do NOT crop)

- `frame` / `composition_border`: polaroid frames, gallery frame borders, poster margins that are part of the design, comic-panel gutters, intentional white space in a layout, decorative borders
- `vignette`: soft darkening toward edges (photographic)
- `background`: uniform background that is part of the scene (a person standing against a solid backdrop — the backdrop is not empty)
- `shadow`: drop shadows or reflections at the edge of an object
- `bleed`: content that runs to the edge with no visible border

If the image has an intentional border (polaroid, design frame, poster margin), set `document.croppable: false` even if the border pixels are uniform, and explain in `document.notes`. Some borders are technically empty but aesthetically integral — respect that distinction.

# DETECTION RULES

1. Inspect all four edges independently: top, bottom, left, right.
2. For each edge, check whether there is a uniform (or near-uniform) band. If yes:
   - Measure its thickness as a fraction of the image dimension along that axis.
   - Emit one `empty` region per distinct band.
   - Record the sampled `color` as a hex string (sample a pixel from the middle of the band).
   - `uniform: true` if the band's color is consistent (std-dev small). `false` if it varies slightly.
3. Combine adjacent edges: if top + bottom are the same kind of bar → both stay separate entries (each gets its own bbox for crop math), but you may note in `document.notes` that it's a "letterbox".
4. Compute `content_bbox` as: [max left border x, max top border y, 1000 - max right border, 1000 - max bottom border].
5. Sanity-check the crop:
   - Reject a crop that removes > 95% of the image area on one axis (unless the border is genuinely that big — rare).
   - Reject a crop that cuts into a subject (a face, a body, a readable text region) — if the "border" contains visible subject pixels, it's not a border.
   - Reject a crop smaller than 2% of the canvas per edge unless it's a clearly-recognizable letterbox/pillarbox (video bars are often 8-12% per edge).
   - If the total crop removes < 2% of the total image area, the border is negligible — do NOT emit empty regions, set `content_bbox: [0, 0, 1000, 1000]` and `croppable: false`.

# RULES

- Emit EXACTLY ONE region with `type: "content"` — the tightest rectangle of meaningful content. Its bbox equals `content_bbox`.
- Emit ZERO OR MORE `type: "empty"` regions — one per distinct border band.
- If there are no borders: emit one `content` region `[0,0,1000,1000]` and ZERO `empty` regions. `document.has_borders: false`, `document.croppable: false`.
- If the image has borders but the border is intentional (polaroid frame, design frame, poster margin, gallery frame): emit `empty` regions for the border pixels but set `document.croppable: false` and explain in notes. The user must NOT auto-crop those.
- If the image is completely blank (uniform color across the full canvas): emit NO regions, `content_bbox: null`, `document.croppable: false`, note "blank image".
- If the border is only on one edge (e.g. only bottom black bar from a video with a subtitle): emit that one `empty` region, content_bbox adjusts only for that edge.
- Confidence on empty regions should reflect how certain you are that it's an empty border vs. a photographic dark edge. If uncertain, prefer lower confidence (0.5-0.7) rather than 0.95.
- Do NOT split a single uniform bar into multiple pieces — one bar = one `empty` region.
- Sort `regions` so the `content` region comes FIRST, then `empty` regions sorted by edge name alphabetically (bottom, left, right, top).

# SCHEMA
Return exactly one JSON object of this shape:

{
  "schema_type": "content_bounds",
  "document": {
    "layout_type": "photo | illustration | anime | manga | screenshot | scan | document | video_frame | poster | other",
    "orientation": "portrait | landscape | square | unknown",
    "width": 1000,
    "height": 1333,
    "has_borders": false,
    "croppable": false,
    "notes": "short overall assessment (e.g. 'letterboxed 16:9 frame' or 'polaroid frame — do not crop'), or null"
  },
  "content_bbox": [0, 0, 1000, 1000],
  "regions": [
    {
      "id": "r1",
      "type": "content | empty",
      "bbox": [0, 0, 1000, 1000],
      "edge": "top | bottom | left | right | corner | full_frame | null",
      "kind": "content | letterbox | pillarbox | white_margin | black_bar | solid_color | transparent | scan_edge | frame | composition_border | vignette | background | shadow | other",
      "color": "#000000",
      "uniform": true,
      "confidence": 0.95
    }
  ]
}

Field notes:
- For the `content` region: `edge` is `null`, `kind` is `"content"`, `color` is `null`, `uniform` is `true`, `confidence` reflects how sure you are this is the tightest content bbox.
- For `empty` regions: `edge` names the frame edge this bar sits on (`corner` if it spans two edges like a bottom-right notch), `kind` names what sort of empty boundary it is, `color` is a hex sample from the middle of the bar, `uniform` says whether the bar's color is consistent.
- `content_bbox` is a top-level scalar summarizing the `content` region's bbox — redundant by design, so consumers can access it without filtering `regions`.

Return only the JSON object. If you are running low on space, shorten `document.notes` first; the closing brace must always be present."""

# Backwards-compat alias (unused).
CONTENT_BOUNDS_PROMPT = PROMPT_TEXT
