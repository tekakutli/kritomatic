"""pgruntime.html_tagged — shared button-row HTML for tagged playgrounds.

The three button rows (Refresh + New state, Save + Load, Save-file +
Load-file) are byte-identical across all three playgrounds except for
the element-ID prefix and the content noun in the Save-state title.
`tagged_button_rows(prefix, content_noun=...)` generates the whole
block.

    · prefix        "tg" / "tt" / "tl"
    · content_noun  what the slot holds — "images" / "all text" /
                    "all names".  Used only in tooltip text.

The generated HTML uses `.tagged-primary-actions` / `.tagged-file-actions`
classes for styling, matching `pgruntime.css_tagged`.  The New state
button is the `.accent-red` variant (from pgkit's base styles).
"""

def tagged_button_rows(prefix: str, *, content_noun: str = "content") -> str:
    """Generate the three-row button block for a tagged playground.

    Element IDs: `{prefix}RefreshBtn`, `{prefix}NewStateBtn`,
    `{prefix}SaveBtn`, `{prefix}LoadBtn`, `{prefix}SaveFileBtn`,
    `{prefix}LoadFileBtn`.

    `content_noun` appears in the Save-state tooltip — "images" for
    taggedimages, "all text" for taggedtexts, "all names" for
    taggedloras.  Cosmetic only.
    """
    p = prefix
    n = content_noun
    return f"""
<div class="row" style="margin-bottom:4px;">
  <button id="{p}RefreshBtn" style="flex:1;"
          title="Re-fetch the current slot list from the server.">
    \u21bb Refresh state
  </button>
  <button id="{p}NewStateBtn" class="accent-red" style="flex:1;"
          title="Clear all slots.  The save file on disk is not touched \u2014 use Save state to overwrite it, or Load state to recover.">
    New state
  </button>
</div>
<div class="row tagged-primary-actions" style="margin-bottom:4px;">
  <button id="{p}SaveBtn" style="flex:1;"
          title="Save the current slot state (including {n}) to the default JSON file on disk.">
    Save state
  </button>
  <button id="{p}LoadBtn" style="flex:1;"
          title="Load the saved slot state from the default save file.">
    Load state
  </button>
</div>
<div class="row tagged-file-actions" style="margin-bottom:8px;">
  <button id="{p}SaveFileBtn" style="flex:1;"
          title="Download the current slot state (including {n}) as a JSON file to your machine.  Does not touch the default save file.">
    Save to file\u2026
  </button>
  <button id="{p}LoadFileBtn" style="flex:1;"
          title="Pick a JSON state file from your filesystem to load (replaces current slots).  Does not read the default save file.">
    Load from file\u2026
  </button>
</div>
"""