#!/usr/bin/env python3
"""
Image Captioning Script for llama.cpp using llama-server
Processes one or more images or all images in a directory via persistent API server

Usage:
    First, start llama-swap (which manages llama-server for you):
        llama_swap_start

    Verify the VL model is loaded:
        curl -s http://127.0.0.1:6006/v1/models | jq -r '.data[].id'
        # expect: qwen3-vl-8b-abliterated

    Then run this script:
        python3 caption_server.py --file /path/to/image.jpg --prompt "Stable Diffusion Prompt"
        python3 caption_server.py [input_path] [--prompt LABEL] [--append TEXT] [--max-tokens N] [--word-limit W]

    For Q&A-style prompts:
        python3 caption_server.py --file image.jpg --prompt "Questionary" --question "What color is the cat?"

    For machine-readable output (training pipelines):
        python3 caption_server.py /path/to/images/ --output-format jsonl
"""

import os
import base64
import glob
import sys
import argparse
import json
import time
import requests
from pathlib import Path
from datetime import datetime
from typing import List, Tuple, Optional

# ------------------------------------------------------------
# Ensure sibling `prompts/` package is importable whether this
# file is executed directly (`python3 caption_server.py`) or
# loaded dynamically via importlib from caption_bridge.py.
# ------------------------------------------------------------
_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

# ============================================
# CONFIGURATION (EDIT THESE)
# ============================================

SERVER_URL  = "http://127.0.0.1:6006/v1/chat/completions"
MODELS_URL  = "http://127.0.0.1:6006/v1/models"
HEALTH_URL  = "http://127.0.0.1:6006/health"

DEFAULT_MODEL = "qwen4-35b-a3b-unbound-vision"
CAPTION_LOG_PATH = "/tmp/captions.txt"

# ============================================
# PROMPT MAPPING - LONG TEXTS (YOU FILL THESE IN)
# ============================================

# Long prompts live in ./prompts/ so this file stays readable.
# Any module in ./prompts/ that defines PROMPT_LABEL + PROMPT_TEXT is
# auto-discovered and merged into PROMPTS below.  A module that also
# declares PROMPT_IS_JSON = True contributes its label to JSON_PROMPTS
# (used downstream for auto token-budget bumping, auto JSON validation,
# and auto-viz generation).
from prompts import PROMPT_REGISTRY, JSON_PROMPT_LABELS

PROMPTS = {
    "Descriptive": "Write a long detailed description for this image.",
    "Descriptive (Casual)": "Write a long descriptive caption for this image in a casual tone.",
    "Straightforward": "Write a long straightforward caption for this image. Begin with the main subject and medium. Mention pivotal elements—people, objects, scenery—using confident, definite language. Focus on concrete details like color, shape, texture, and spatial relationships. Show how elements interact. Omit mood and speculative wording. If text is present, quote it exactly. Note any watermarks, signatures, or compression artifacts. Never mention what's absent, resolution, or unobservable details. Vary your sentence structure and keep the description concise, without starting with “This image is...” or similar phrasing.",
    "Stable Diffusion Prompt": "Output a long stable diffusion prompt that is indistinguishable from a real stable diffusion prompt.",
    "Danbooru tag list": "Generate a comma-separated list of Danbooru tags for this image. Tags must be lowercase_with_underscores. Place a space after each comma. Do NOT include any prefixes like 'artist:', 'copyright:', 'character:', or 'meta:'. Only output the raw tags. Start with character count (e.g., 1girl, 2boys), then appearance, clothing, accessories, pose, expression, actions, background. Use standard Danbooru syntax. No extra text, no line breaks. Output 20-40 tags. Example: 1girl, solo, long_hair, blue_eyes, sitting, smile, nurse, hat",
    "e621 tag list": "Write a comma-separated list of e621 tags for this image. Do NOT include prefixes like 'general:', 'meta:', or 'lore:'. Do NOT put each tag on a new line. Output as a simple comma-separated list. Example: 1boy, solo, blue_eyes, blonde_hair, sitting",
    "Booru-like tag list": "Output only a comma-separated list of tags for this image. Place a space after each comma. Do not include any introductory text, explanations, markdown formatting, line breaks, or section headers. Do not use labels like 'Character & Appearance:', 'Action & Scene:', or 'Art Style & Detailing:'. Just the raw tags. Example: nurse, catgirl, fox girl, anime, female, black hair, white uniform, blush, smile, cute, medical, fetish",
    "Art Critic": "Analyze this image like an art critic would with information about its composition, style, symbolism, the use of color, light, any artistic movement it might belong to, etc. Keep it long.",
    "Product Listing": "Write a long caption for this image as though it were a product listing.",
    "Social Media Post": "Write a long caption for this image as if it were being used for a social media post.",
    "Explicit Adult (NSFW)": "Generate an explicit and vivid caption for this image that accurately describes all visible elements, including sexual or violent actions. Use intense language typical of adult themes. Match the intensity of your description to what is actually shown. Don't sanitize explicit content, but also don't make innocent content sound more vulgar than it is. Ensure the tone aligns with the image's content and highlight specific details such as body positions, clothing, facial expressions, and any explicit acts.",
    "Text Extractor": "Extract and output ONLY the exact text visible in this image. Include text from speech bubbles, signs, labels, watermarks, or any other written content. Preserve capitalization, punctuation, and line breaks where visible. Do not describe the image, add commentary, or include any extra text. Output only the text found. If multiple text elements exist, list them in the order they appear, each on a new line. If no text is visible, output 'NO TEXT FOUND'.",
    "Text Extractor Translate English": "Extract all text visible in this image—including speech bubbles, signs, labels, watermarks, or any other written content—in the order it appears. If the text is NOT in English, translate it into natural, fluent English while preserving capitalization, line breaks, lists, and overall layout. If the text IS already in English, fix any grammar, spelling, and punctuation errors while keeping its wording and layout intact. Preserve code snippets, URLs, file paths, and proper nouns verbatim. Do not describe the image, add commentary, or include quotes or markdown fences. Output ONLY the resulting text, or 'NO TEXT FOUND' if no text is visible.",
    "Text Extractor Translate Spanish": "Extract all text visible in this image—including speech bubbles, signs, labels, watermarks, or any other written content—in the order it appears. If the text is NOT in Spanish, translate it into natural, fluent Spanish while preserving capitalization, line breaks, lists, and overall layout. If the text IS already in Spanish, fix any grammar, spelling, and punctuation errors while keeping its wording and layout intact. Preserve code snippets, URLs, file paths, and proper nouns verbatim. Do not describe the image, add commentary, or include quotes or markdown fences. Output ONLY the resulting text, or 'NO TEXT FOUND' if no text is visible.",
    "Questionary": "You are a precise image Q&A system. Answer the user's question about this image with the minimum words necessary. Use only factual information visible in the image. If the answer is yes/no, respond with only 'yes' or 'no'. If asking for a quantity, respond with only the number. If asking for a color, object, or attribute, respond with only the name. If the requested information is not visible in the image, respond with 'not visible'. Do not add explanations, complete sentences, or any extra text. Do not describe the image. Answer only what was asked.",
    "Interpretation": "You are an analytical image Q&A system. Answer the user's question about this image with clear, direct statements. Use evidence visible in the image to support your answer. Provide brief explanations when helpful. Use complete but concise sentences. If the answer involves ambiguity or artistic interpretation, acknowledge it briefly. If the requested information is not visible, state 'not visible' and suggest what might be inferred. Answer the question directly before adding any explanation.",
    "LLM": "You are describing this image to another language model that cannot see it. Your goal is to convey enough visual and contextual information so the other LLM understands the scene as if it had seen it. Focus on: the relationship between any text present (speech bubbles, signs, labels) and the visual elements. Explain abstract situations, implied actions, emotional tone, narrative tension, and any subtext that can be inferred. Describe character expressions, body language, spatial relationships, and environmental details. Connect the dots between what is seen and what it means. Assume the other LLM is intelligent but blind to the image. Be thorough but concise. Use natural language.",
    # Auto-discovered from ./prompts/*.py — each module must define
    # PROMPT_LABEL (str) and PROMPT_TEXT (str).
    **PROMPT_REGISTRY,
}

QUESTION_PROMPTS = {"Questionary", "Interpretation"}

# Prompts whose expected output is a single JSON object.  Derived from
# the `PROMPT_IS_JSON = True` marker in ./prompts/*.py.
JSON_PROMPTS = set(JSON_PROMPT_LABELS)

# ============================================
# DEFAULT PROMPT - UNCOMMENT THE ONE YOU WANT
# ============================================

DEFAULT_PROMPT_LABEL = "e621 tag list"

# ============================================
# OPTIONAL SETTINGS
# ============================================

EXTENSIONS = ['.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp']
TEMP = 0.2
DEFAULT_MAX_TOKENS = 300
JSON_MAX_TOKENS = 8192
TIMEOUT = 120

RETRY_COUNT = 1
RETRY_DELAY = 2
HEALTH_CHECK_TIMEOUT = 5
ERROR_SENTINEL = "__ERROR__:"

# ============================================
# METADATA & LOGGING HELPERS
# ============================================

def get_prompt_metadata() -> dict:
    """Expose prompt options and question requirements for callers/GUIs."""
    options = list(PROMPTS.keys())
    return {
        "options": options,
        "question_prompts": sorted(QUESTION_PROMPTS),
        "default": DEFAULT_PROMPT_LABEL if DEFAULT_PROMPT_LABEL in PROMPTS else (options[0] if options else ""),
    }


def append_caption_log(caption: str,
                       image_path: str,
                       prompt_label: str,
                       question: Optional[str] = None,
                       log_path: str = CAPTION_LOG_PATH) -> None:
    """Append a caption entry with hour/timestamp and image location info."""
    abs_path = os.path.abspath(image_path)
    p = Path(abs_path)
    now = datetime.now()
    entry_lines = [
        "",
        "################################################################################",
        f"## ENTRY | {now.strftime('%Y-%m-%d %H:%M:%S')} (Hour: {now.strftime('%H')}) | {p.name}",
        "################################################################################",
        f"Time:      {now.strftime('%Y-%m-%d %H:%M:%S')} (Hour: {now.strftime('%H')})",
        f"File:      {p.name}",
        f"Location:  {p.parent}",
        f"Full Path: {abs_path}",
        f"Prompt:    {prompt_label}",
    ]
    if question:
        entry_lines.append(f"Question:  {question}")
    entry_lines.extend([
        "-" * 60,
        caption,
        "",
    ])
    with open(log_path, "a", encoding="utf-8") as f:
        f.write("\n".join(entry_lines) + "\n")

# ============================================
# SERVER FUNCTIONS
# ============================================

def check_server_health(model: str = DEFAULT_MODEL) -> bool:
    """Check that llama-swap is running AND that the target model is configured."""
    try:
        response = requests.get(MODELS_URL, timeout=HEALTH_CHECK_TIMEOUT)
        if response.status_code != 200:
            return False
        try:
            ids = [m.get("id") for m in response.json().get("data", [])]
        except (ValueError, AttributeError):
            return False
        return model in ids
    except requests.exceptions.ConnectionError:
        return False
    except Exception:
        return False


def get_prompt_text(prompt_label: str, question: Optional[str] = None) -> Optional[str]:
    """Return the prompt text for a given label."""
    if prompt_label not in PROMPTS:
        print(f"WARNING: Prompt label '{prompt_label}' not found. Using default '{DEFAULT_PROMPT_LABEL}'.")
        prompt_label = DEFAULT_PROMPT_LABEL

    base = PROMPTS.get(prompt_label, "")

    if prompt_label in QUESTION_PROMPTS:
        if not question:
            print(f"ERROR: prompt '{prompt_label}' requires --question \"...\" to be provided.")
            print(f"  Example: --prompt \"{prompt_label}\" --question \"What color is the cat?\"")
            return None
        return f"{base}\n\nQuestion: {question}"

    if question:
        return f"{base}\n\n{question}"

    return base


def get_mime_type(image_path: str) -> str:
    """Determine mime type based on file extension"""
    ext = Path(image_path).suffix.lower()
    mime_types = {
        '.jpg': 'image/jpeg',
        '.jpeg': 'image/jpeg',
        '.png': 'image/png',
        '.gif': 'image/gif',
        '.webp': 'image/webp',
        '.bmp': 'image/bmp'
    }
    return mime_types.get(ext, 'image/jpeg')


def _is_json_prompt_text(prompt_text: str) -> bool:
    """True if prompt_text corresponds to a JSON-output prompt.

    Matches by exact text OR base text followed by a modification suffix
    (\\n, " ", ...). The suffix separators correspond to how
    get_prompt_text() and main() append --question, --append, and
    --word-limit to the base text.

    Used as a fallback when callers don't pass prompt_label explicitly
    (e.g. legacy nautilus / browser scripts that call
    caption_image_via_server directly with just (image, prompt_text)).
    """
    if not prompt_text:
        return False
    for label in JSON_PROMPTS:
        base = PROMPTS.get(label)
        if not base:
            continue
        if prompt_text == base:
            return True
        if prompt_text.startswith(base + "\n"):
            return True
        if prompt_text.startswith(base + " "):
            return True
    return False


def _is_json_prompt(prompt_label: Optional[str], prompt_text: str) -> bool:
    """True if this call resolves to a JSON-output prompt."""
    if prompt_label and prompt_label in JSON_PROMPTS:
        return True
    return _is_json_prompt_text(prompt_text)


def resolve_max_tokens(prompt_label: Optional[str],
                        prompt_text: str = "",
                        explicit: Optional[int] = None) -> int:
    """Resolve the max_tokens budget for a call.

    Resolution order:
      1. `explicit` if not None — the caller's explicit override always wins
      2. prompt_label in JSON_PROMPTS -> JSON_MAX_TOKENS
      3. prompt_text matches a JSON prompt (prefix fallback, for callers
         that didn't pass prompt_label) -> JSON_MAX_TOKENS
      4. DEFAULT_MAX_TOKENS
    """
    if explicit is not None:
        return explicit
    if prompt_label and prompt_label in JSON_PROMPTS:
        return JSON_MAX_TOKENS
    if _is_json_prompt_text(prompt_text):
        return JSON_MAX_TOKENS
    return DEFAULT_MAX_TOKENS


def caption_image_via_server(image_path: str, prompt_text: str,
                              server_url: str = SERVER_URL,
                              model: str = DEFAULT_MODEL,
                              temp: float = TEMP,
                              max_tokens: Optional[int] = None,
                              timeout: int = TIMEOUT,
                              retries: int = RETRY_COUNT,
                              prompt_label: Optional[str] = None,
                              auto_viz: bool = True,
                              open_browser: bool = True,
                              on_viz=None) -> str:
    """Send image to llama-swap (which proxies to llama-server) and return caption.

    max_tokens resolution:
      - explicit int -> use as-is
      - None + prompt_label in JSON_PROMPTS -> JSON_MAX_TOKENS (8192)
      - None + prompt_text matches a JSON prompt -> JSON_MAX_TOKENS
      - None otherwise -> DEFAULT_MAX_TOKENS (300)

    Auto-viz (when auto_viz=True, the default):
      After a successful caption for a JSON-output prompt, an annotated
      HTML is written next to the source image at
      <image_stem>_<schema_type>_viz.html. With open_browser=True
      (default) the HTML is opened in the default browser via
      webbrowser.open(). The path is also printed to stderr (`viz: ...`)
      and passed to on_viz(path) if that callable is supplied.

      The actual viz work lives in caption_autoviz.viz_caption_json,
      imported lazily on first use so caption_server has no hard
      dependency on caption_autoviz.py being present.

    For non-JSON prompts, or when auto_viz=False, no viz is generated.
    For batch callers (process_directory, multi-file loops), pass
    auto_viz=False to avoid one HTML per image.
    """
    if not os.path.exists(image_path):
        return f"{ERROR_SENTINEL} File not found: {image_path}"

    if not os.access(image_path, os.R_OK):
        return f"{ERROR_SENTINEL} File not readable: {image_path}"

    try:
        with open(image_path, 'rb') as f:
            b64_image = base64.b64encode(f.read()).decode('utf-8')
    except OSError as e:
        return f"{ERROR_SENTINEL} Could not read image: {e}"

    mime_type = get_mime_type(image_path)

    max_tokens = resolve_max_tokens(prompt_label, prompt_text, max_tokens)

    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt_text},
                    {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64_image}"}}
                ]
            }
        ],
        "temperature": temp,
        "max_tokens": max_tokens,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
    }

    last_error = None
    for attempt in range(retries + 1):
        try:
            response = requests.post(server_url, json=payload, timeout=timeout)
        except requests.exceptions.Timeout:
            last_error = f"Request timed out after {timeout} seconds"
            if attempt < retries:
                time.sleep(RETRY_DELAY)
                continue
            return f"{ERROR_SENTINEL} {last_error}"
        except requests.exceptions.ConnectionError:
            last_error = f"Cannot connect to llama-swap at {server_url}"
            if attempt < retries:
                time.sleep(RETRY_DELAY)
                continue
            return f"{ERROR_SENTINEL} {last_error}"
        except Exception as e:
            return f"{ERROR_SENTINEL} {e}"

        if response.status_code == 200:
            try:
                result = response.json()
                caption = result['choices'][0]['message']['content'].strip()
                if not caption:
                    caption = "(empty response from model)"
            except (KeyError, IndexError, ValueError) as e:
                return f"{ERROR_SENTINEL} Malformed response: {e}"

            # Auto-viz for JSON prompts on success. Lazy import so
            # caption_server has no hard dependency on caption_autoviz.
            if (auto_viz
                    and not caption.startswith(ERROR_SENTINEL)
                    and _is_json_prompt(prompt_label, prompt_text)):
                try:
                    from caption_autoviz import viz_caption_json as _viz
                    viz_path = _viz(image_path, caption, open_browser=open_browser)
                    if viz_path:
                        print(f"viz: {viz_path}", file=sys.stderr)
                        if callable(on_viz):
                            try:
                                on_viz(viz_path)
                            except Exception:
                                pass
                except Exception as e:
                    print(f"WARNING: auto-viz failed: {e}", file=sys.stderr)

            return caption

        if 500 <= response.status_code < 600 and attempt < retries:
            last_error = f"HTTP {response.status_code}: {response.text[:200]}"
            time.sleep(RETRY_DELAY)
            continue

        return f"{ERROR_SENTINEL} HTTP {response.status_code} - {response.text[:200]}"

    return f"{ERROR_SENTINEL} {last_error or 'unknown failure'}"


def find_images(input_dir: str, extensions: List[str], recursive: bool = True) -> List[str]:
    """Find all images in directory matching extensions, skipping hidden directories."""
    images = []
    pattern = "**/*" if recursive else "*"

    for ext in extensions:
        search_pattern = os.path.join(input_dir, pattern + ext)
        found = glob.glob(search_pattern, recursive=recursive)
        for f in found:
            rel = os.path.relpath(f, input_dir)
            if any(part.startswith('.') for part in Path(rel).parts):
                continue
            images.append(f)

    return sorted(list(set(images)))


def is_image_file(filepath: str) -> bool:
    """Check if a file is an image based on extension"""
    return any(filepath.lower().endswith(ext) for ext in EXTENSIONS)


def _caption_parse_ok(caption: str, label: str) -> Optional[bool]:
    """Return True if caption is valid JSON for a JSON-format prompt,
    False if not, or None if the label is not a JSON prompt.
    """
    if label not in JSON_PROMPTS:
        return None
    if caption.startswith(ERROR_SENTINEL):
        return False
    try:
        json.loads(caption)
        return True
    except (ValueError, TypeError):
        return False


def format_output(caption: str, image_path: str, rel_path: str,
                  label: str, model: str, max_tokens: int,
                  fmt: str) -> str:
    """Format one caption block for the given output format."""
    if fmt == "jsonl":
        record = {
            "file": Path(image_path).name,
            "path": rel_path,
            "image_abs": os.path.abspath(image_path),
            "caption": caption,
            "prompt_label": label,
            "model": model,
            "max_tokens": max_tokens,
            "temperature": TEMP,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "error": caption.startswith(ERROR_SENTINEL),
        }
        parse_ok = _caption_parse_ok(caption, label)
        if parse_ok is not None:
            record["parse_ok"] = parse_ok
            if parse_ok is False:
                record["error"] = True
        return json.dumps(record, ensure_ascii=False) + "\n"

    return (
        "-" * 50 + "\n"
        f"FILE: {Path(image_path).name}\n"
        f"PATH: {rel_path}\n"
        "\n"
        f"{caption}\n"
        "\n"
    )


def process_single_image(image_path: str, prompt_text: str,
                         output_path: str = None, print_only: bool = False,
                         prompt_label: str = None,
                         model: str = DEFAULT_MODEL,
                         temp: float = TEMP,
                         max_tokens: Optional[int] = None,
                         fmt: str = "txt",
                         question: Optional[str] = None,
                         append_log: bool = True,
                         log_path: str = CAPTION_LOG_PATH,
                         auto_viz: bool = True,
                         open_browser: bool = True) -> str:
    """Process a single image, append to /tmp/captions.txt if requested, and return caption.

    auto_viz / open_browser are passed through to caption_image_via_server —
    see that function's docstring for the resolution rules.
    """
    filename = Path(image_path).name
    label = prompt_label if prompt_label else DEFAULT_PROMPT_LABEL

    print(f"Processing: {filename}")
    caption = caption_image_via_server(image_path, prompt_text,
                                        model=model, temp=temp,
                                        max_tokens=max_tokens,
                                        prompt_label=label,
                                        auto_viz=auto_viz,
                                        open_browser=open_browser)

    if append_log and log_path:
        append_caption_log(caption, image_path, label, question=question, log_path=log_path)

    if _caption_parse_ok(caption, label) is False:
        print(f"⚠ JSON parse failed for label '{label}' — likely truncated; "
              f"try higher --max-tokens", file=sys.stderr)

    if print_only:
        print("\n" + "=" * 50)
        print("CAPTION:")
        print("=" * 50)
        print(caption)
        print("=" * 50)
        return caption

    if output_path:
        if fmt == "jsonl":
            with open(output_path, 'w', encoding='utf-8') as out:
                out.write(format_output(caption, image_path, filename,
                                        label, model, max_tokens, fmt))
        else:
            with open(output_path, 'w', encoding='utf-8') as out:
                out.write("=" * 60 + "\n")
                out.write(f"Image Caption Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
                out.write(f"Model: {model} (via llama-swap)\n")
                out.write(f"Input Image: {os.path.abspath(image_path)}\n")
                out.write(f"Prompt Label: {label}\n")
                out.write(f"Temperature: {temp}\n")
                out.write(f"Max Tokens: {max_tokens}\n")
                out.write("=" * 60 + "\n\n")
                out.write(f"{caption}\n")
        print(f"Caption saved to: {output_path}")

    print("\n" + "-" * 50)
    print("CAPTION:")
    print("-" * 50)
    print(caption)
    print("-" * 50)

    return caption


def process_directory(input_dir: str, prompt_text: str, output_path: str,
                      prompt_label: str = None,
                      model: str = DEFAULT_MODEL,
                      temp: float = TEMP,
                      max_tokens: Optional[int] = None,
                      fmt: str = "txt",
                      question: Optional[str] = None,
                      append_log: bool = True,
                      log_path: str = CAPTION_LOG_PATH,
                      auto_viz: bool = False) -> Tuple[int, int]:
    """Process all images in a directory.

    Batch mode: auto_viz defaults False so we don't generate one HTML
    per image in a large directory. Callers wanting per-image viz can
    pass auto_viz=True explicitly.
    """
    label = prompt_label if prompt_label else DEFAULT_PROMPT_LABEL

    print(f"Scanning for images in: {input_dir}")
    images = find_images(input_dir, EXTENSIONS, recursive=True)

    if not images:
        print(f"No images found with extensions: {', '.join(EXTENSIONS)}")
        return 0, 0

    print(f"Found {len(images)} images")
    print("\nStarting captioning...\n")

    success_count = 0
    failed_count = 0

    with open(output_path, 'w', encoding='utf-8') as out:
        if fmt == "txt":
            out.write("=" * 60 + "\n")
            out.write(f"Image Captions Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            out.write(f"Model: {model} (via llama-swap)\n")
            out.write(f"Input Directory: {input_dir}\n")
            out.write(f"Prompt Label: {label}\n")
            out.write(f"Temperature: {temp}\n")
            out.write(f"Max Tokens: {max_tokens}\n")
            out.write("=" * 60 + "\n\n")

        for idx, image_path in enumerate(images, 1):
            rel_path = os.path.relpath(image_path, input_dir)

            print(f"[{idx}/{len(images)}] Processing: {rel_path}")

            caption = caption_image_via_server(image_path, prompt_text,
                                                model=model, temp=temp,
                                                max_tokens=max_tokens,
                                                prompt_label=label,
                                                auto_viz=auto_viz,
                                                open_browser=False)

            if append_log and log_path:
                append_caption_log(caption, image_path, label, question=question, log_path=log_path)

            out.write(format_output(caption, image_path, rel_path,
                                    label, model, max_tokens, fmt))
            out.flush()

            if caption.startswith(ERROR_SENTINEL):
                failed_count += 1
                print(f"  ✗ Failed: {caption[len(ERROR_SENTINEL):].strip()[:100]}")
            else:
                success_count += 1
                preview = caption[:60] + "..." if len(caption) > 60 else caption
                preview = preview.replace('\n', ' ')
                print(f"  ✓ {preview}")
                if _caption_parse_ok(caption, label) is False:
                    print(f"  ⚠ JSON parse failed for label '{label}' — likely truncated; "
                          f"try higher --max-tokens", file=sys.stderr)

        if fmt == "txt":
            out.write("=" * 60 + "\n")
            out.write(f"PROCESSING COMPLETE\n")
            out.write(f"Total images: {len(images)}\n")
            out.write(f"Successful: {success_count}\n")
            out.write(f"Failed: {failed_count}\n")
            out.write("=" * 60 + "\n")

    return success_count, failed_count


def print_server_instructions(model: str = DEFAULT_MODEL):
    """Print instructions for getting llama-swap up with the VL model."""
    print("\n" + "!" * 60)
    print(f"ERROR: llama-swap is not running, or model '{model}' is not loaded")
    print("!" * 60)
    print()
    print("Start llama-swap via your bashrc function:")
    print("  llama_swap_start")
    print()
    print("Or check what llama-swap is currently serving:")
    print("  curl -s http://127.0.0.1:6006/v1/models | jq -r '.data[].id'")
    print()
    print(f"Expected to see: {model}")
    print()
    print("If llama-swap is running but the VL model is missing, check its config:")
    print("  grep -A2 'qwen3-vl' /home/tekakutli/files/org/dotfiles/llama-swap/config.yaml")
    print()
    print("Model files (should be present on NVMe @models subvolume):")
    print(f"  /mnt/models/Qwen3-VL-8B-Instruct-abliterated-v2.Q5_K_M.gguf")
    print(f"  /mnt/models/Qwen3-VL-8B-Instruct-abliterated-v2.mmproj-f16.gguf")
    print("=" * 60)


def resolve_targets(file_args: Optional[List[str]], positional_path: Optional[str]) -> List[str]:
    """Combine explicit --file/-f arguments and optional positional input_path."""
    targets: List[str] = []
    if file_args:
        targets.extend(file_args)
    if positional_path is not None:
        targets.append(positional_path)
    return targets


def main():
    parser = argparse.ArgumentParser(
        description='Caption images using llama-swap (persistent OpenAI-compatible API)',
        epilog='Examples:\n'
               '  python3 caption_server.py --file /path/to/image.jpg --prompt "Stable Diffusion Prompt"\n'
               '  python3 caption_server.py --file img1.png --file img2.png --prompt "Descriptive"\n'
               '  python3 caption_server.py /path/to/image.jpg\n'
               '  python3 caption_server.py /path/to/image.jpg --prompt "Art Critic" --append "Focus on colors"\n'
               '  python3 caption_server.py /path/to/image.jpg --prompt "Art Critic" --word-limit 200 --max-tokens 500\n'
               '  python3 caption_server.py --file image.jpg --prompt "Questionary" --question "What color is the hat?"\n'
               '  python3 caption_server.py /path/to/images/ --output-format jsonl > captions.jsonl\n'
               '  python3 caption_server.py --status\n'
    )
    parser.add_argument('input_path', nargs='?', default=None,
                        help='Image file or directory containing images (optional if --file is used)')
    parser.add_argument('--file', '-f', action='append', dest='files', default=None,
                        help='Explicit image file path (can be passed multiple times)')
    parser.add_argument('--prompt', '-p', type=str, default=None,
                        help=f'Prompt label (default: {DEFAULT_PROMPT_LABEL})')
    parser.add_argument('--append', '-a', type=str, default=None,
                        help='Additional text to append to the prompt (e.g., "Focus on the background")')
    parser.add_argument('--question', '-q', type=str, default=None,
                        help=f'Question to ask (required for {sorted(QUESTION_PROMPTS)})')
    parser.add_argument('--word-limit', '-w', type=int, default=None,
                        help='Keep response under specified number of words (e.g., -w 200). Soft instruction; the model may exceed it.')
    parser.add_argument('--output', '-o', type=str, default=None,
                        help='Output file path (default: auto-generated based on input)')
    parser.add_argument('--output-format', type=str, choices=['txt', 'jsonl'],
                        default='txt',
                        help='Output format: "txt" (human-readable) or "jsonl" (one JSON per line)')
    parser.add_argument('--log-file', type=str, default=CAPTION_LOG_PATH,
                        help=f'Append log path (default: {CAPTION_LOG_PATH})')
    parser.add_argument('--no-log', action='store_true',
                        help=f'Do not append captions to {CAPTION_LOG_PATH}')
    parser.add_argument('--print-only', action='store_true',
                        help='Print caption to console only (don\'t save to file). Single images only.')
    parser.add_argument('--status', '-s', action='store_true',
                        help='Check if llama-swap is running and the model is available, then exit')
    parser.add_argument('--dump-prompts-json', action='store_true',
                        help='Print prompt options and question-required labels as JSON and exit')
    parser.add_argument('--model', '-m', type=str, default=DEFAULT_MODEL,
                        help=f'Model ID (default: {DEFAULT_MODEL})')
    parser.add_argument('--temperature', '-t', type=float, default=TEMP,
                        help=f'Sampling temperature (default: {TEMP})')
    parser.add_argument('--max-tokens', '-n', type=int, default=None,
                        help=f'Maximum tokens to generate. If omitted, auto-resolved '
                             f'from prompt label ({JSON_MAX_TOKENS} for JSON prompts, '
                             f'{DEFAULT_MAX_TOKENS} otherwise).')

    args = parser.parse_args()

    if args.dump_prompts_json:
        print(json.dumps(get_prompt_metadata(), ensure_ascii=False))
        return 0

    append_log = not args.no_log

    if args.status:
        if check_server_health(args.model):
            print(f"✓ llama-swap is running; model '{args.model}' is registered")
            return 0
        else:
            print(f"✗ llama-swap not reachable, or model '{args.model}' not in its config")
            print_server_instructions(args.model)
            return 1

    if not check_server_health(args.model):
        print_server_instructions(args.model)
        return 1

    prompt_label = args.prompt if args.prompt is not None else DEFAULT_PROMPT_LABEL
    prompt_text = get_prompt_text(prompt_label, question=args.question)

    if prompt_text is None:
        return 1

    if args.append:
        prompt_text = f"{prompt_text}\n\n{args.append}"

    if args.word_limit:
        word_instruction = f" Keep your response under {args.word_limit} words."
        prompt_text = f"{prompt_text}{word_instruction}"

    max_tokens = resolve_max_tokens(prompt_label, prompt_text, args.max_tokens)

    targets = resolve_targets(args.files, args.input_path)

    if not targets:
        print("No input provided. Enter image path: ", end='')
        image_path = input().strip()
        if not image_path:
            print("ERROR: No image path provided.")
            return 1
        targets = [image_path]

    resolved_targets = [os.path.abspath(t) for t in targets]
    for p in resolved_targets:
        if not os.path.exists(p):
            print(f"ERROR: Path not found: {p}")
            return 1

    if len(resolved_targets) > 1:
        # Multi-file: batch-like, no per-file browser open.
        for single_path in resolved_targets:
            if not (os.path.isfile(single_path) and is_image_file(single_path)):
                print(f"ERROR: Expected image file when passing multiple inputs, got: {single_path}")
                return 1
            if args.print_only:
                out_path = None
            elif args.output:
                out_path = args.output
            else:
                image_dir = os.path.dirname(single_path)
                image_name = Path(single_path).stem
                ext = "jsonl" if args.output_format == "jsonl" else "txt"
                out_path = os.path.join(image_dir, f"{image_name}_caption.{ext}")

            process_single_image(
                single_path, prompt_text, out_path, args.print_only,
                prompt_label, args.model, args.temperature,
                max_tokens, args.output_format,
                question=args.question, append_log=append_log, log_path=args.log_file,
                auto_viz=False, open_browser=False
            )
        return 0

    input_path = resolved_targets[0]

    print("=" * 60)
    print(f"Server: {SERVER_URL}")
    print(f"Model: {args.model}")
    print(f"Input Path: {input_path}")
    print(f"Prompt Label: {prompt_label}")
    if args.question:
        print(f"Question: {args.question}")
    if args.append:
        print(f"Appended Text: {args.append}")
    if args.word_limit:
        print(f"Word Limit: {args.word_limit} (soft)")
    print(f"Temperature: {args.temperature}")
    print(f"Max Tokens: {max_tokens}")
    print(f"Output Format: {args.output_format}")
    print("=" * 60)
    print()

    single_image = os.path.isfile(input_path) and is_image_file(input_path)

    if single_image:
        if args.print_only:
            output_path = None
        elif args.output:
            output_path = args.output
        else:
            image_dir = os.path.dirname(input_path)
            image_name = Path(input_path).stem
            ext = "jsonl" if args.output_format == "jsonl" else "txt"
            output_path = os.path.join(image_dir, f"{image_name}_caption.{ext}")

        process_single_image(
            input_path, prompt_text, output_path, args.print_only,
            prompt_label, args.model, args.temperature,
            max_tokens, args.output_format,
            question=args.question, append_log=append_log, log_path=args.log_file,
            auto_viz=True, open_browser=True
        )
    else:
        if not os.path.isdir(input_path):
            print(f"ERROR: Path is not a directory: {input_path}")
            return 1

        if args.print_only:
            print("ERROR: --print-only not supported for directories")
            return 1

        if args.output:
            output_path = args.output
        else:
            ext = "jsonl" if args.output_format == "jsonl" else "txt"
            output_path = os.path.join(input_path, f"captions_{Path(input_path).name}.{ext}")

        success, failed = process_directory(
            input_path, prompt_text, output_path,
            prompt_label, args.model, args.temperature,
            max_tokens, args.output_format,
            question=args.question, append_log=append_log, log_path=args.log_file,
            auto_viz=False
        )

        print("\n" + "=" * 50)
        print("COMPLETE!")
        print(f"Total images processed: {success + failed}")
        print(f"Successful: {success}")
        print(f"Failed: {failed}")
        print(f"Output saved to: {output_path}")
        print("=" * 50)

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n\nInterrupted by user.")
        sys.exit(130)