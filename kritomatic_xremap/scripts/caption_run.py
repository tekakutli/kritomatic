#!/usr/bin/env python3
"""
caption_run.py — direct runner for the caption pipeline.

Usage:
    python3 caption_run.py <image_path> --prompt <prompt_label> [options]

    python3 caption_run.py photo.jpg --prompt "Layout JSON" > layout.json
    python3 caption_run.py photo.jpg --prompt "Questionary" --question "what color is the hat?"

Stdout:  the caption text, nothing else.
Stderr:  only errors.
Exit:    0 on success, 1 on failure (including JSON-parse failures
         for prompts whose output is expected to be JSON).

For JSON-output prompts (e.g. "Layout JSON"):
  * max_tokens is auto-bumped to JSON_MAX_TOKENS (8192) so the
    response won't truncate mid-string,
  * the caption is JSON-parsed before printing — a truncated answer
    exits 1 with a hint instead of dumping garbage to stdout.

For everything else, caption_server's own defaults apply.
"""

import argparse
import json
import os
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
sys.path.insert(0, str(SCRIPT_DIR))

from caption_server import (   # noqa: E402
    caption_image_via_server,
    get_prompt_text,
    get_prompt_metadata,
    DEFAULT_MODEL,
    DEFAULT_PROMPT_LABEL,
    DEFAULT_MAX_TOKENS,
    TEMP,
    ERROR_SENTINEL,
    JSON_PROMPTS,
)

# ===== CONFIGURABLE SETTINGS =====
PROMPT_LABEL    = "Layout JSON"     # default when --prompt is omitted
IMAGE_PATH      = "path/to/image.png"  # default when image arg is omitted
MODEL           = DEFAULT_MODEL
TEMPERATURE     = TEMP
JSON_MAX_TOKENS = 8192              # auto-applied for JSON-output prompts
# =================================


def eprint(*args, **kwargs):
    print(*args, file=sys.stderr, **kwargs)


def main():
    parser = argparse.ArgumentParser(
        prog="caption_run.py",
        description=(
            "Run a caption prompt against an image. "
            "The caption is printed to stdout; diagnostics go to stderr."
        ),
    )
    parser.add_argument("image_path", nargs="?", default=IMAGE_PATH)
    parser.add_argument("--prompt", "-p", dest="prompt_label",
                        default=PROMPT_LABEL,
                        help=f"Prompt label (default: {PROMPT_LABEL!r}). "
                             f"Discover labels with `caption_server.py --dump-prompts-json`.")
    parser.add_argument("--question", "-q", default=None,
                        help="Question text (required for Q&A prompts).")
    parser.add_argument("--model", "-m", default=MODEL)
    parser.add_argument("--max-tokens", "-n", type=int, default=None,
                        help="Override the auto token budget.")
    parser.add_argument("--temperature", "-t", type=float, default=TEMPERATURE)
    args = parser.parse_args()

    # -- Validate inputs before touching the server.
    if not os.path.exists(args.image_path):
        eprint(f"error: file not found: {args.image_path}")
        return 1

    meta = get_prompt_metadata()
    if args.prompt_label not in meta["options"]:
        eprint(f"error: unknown prompt '{args.prompt_label}'")
        eprint(f"  available: {', '.join(meta['options'])}")
        return 1

    is_json = args.prompt_label in JSON_PROMPTS
    needs_question = args.prompt_label in meta["question_prompts"]

    if needs_question and not args.question:
        eprint(f"error: prompt '{args.prompt_label}' requires --question")
        return 1

    # -- Auto-pick token budget.
    if args.max_tokens is not None:
        max_tokens = args.max_tokens
    elif is_json:
        max_tokens = JSON_MAX_TOKENS
    else:
        max_tokens = DEFAULT_MAX_TOKENS

    prompt_text = get_prompt_text(args.prompt_label, question=args.question)
    if prompt_text is None:
        return 1

    # -- Run.
    caption = caption_image_via_server(
        args.image_path,
        prompt_text,
        model=args.model,
        temp=args.temperature,
        max_tokens=max_tokens,
    )

    if caption.startswith(ERROR_SENTINEL):
        eprint(f"error: {caption[len(ERROR_SENTINEL):].strip()}")
        return 1

    # -- Auto-validate JSON-output prompts.
    if is_json:
        try:
            json.loads(caption)
        except (ValueError, TypeError) as e:
            eprint(f"error: JSON parse failed: {e}")
            eprint(f"  hint: response was {len(caption)} chars, "
                   f"{max_tokens} token budget")
            eprint(f"  hint: retry with --max-tokens {max_tokens * 2}")
            return 1

    # -- Success. stdout gets the caption only.
    print(caption)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        eprint("interrupted.")
        sys.exit(130)
