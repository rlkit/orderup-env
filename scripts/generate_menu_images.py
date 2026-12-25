"""Generate one photo per menu item with the OpenAI image API.

Reads data/menu.json, writes data/menu_images/<item id>.png, and records the
path on each item as "image". Items that already have a file are skipped, so
the script can be re-run after a failure.

Usage:
    python3 scripts/generate_menu_images.py            # every item
    python3 scripts/generate_menu_images.py chicken-65 # only the named items
    python3 scripts/generate_menu_images.py --force    # regenerate existing files

Needs OPENAI_API_KEY in the environment or in .env at the repo root.
"""

import base64
import json
import os
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MENU = ROOT / "data" / "menu.json"
OUT = ROOT / "data" / "menu_images"
MODEL = os.environ.get("MENU_IMAGE_MODEL", "gpt-image-2")
SIZE = "1024x1024"
QUALITY = "medium"

STYLE = (
    "Realistic restaurant menu photograph, shot from a 45 degree angle, "
    "served the way a South Indian biryani restaurant serves it, on a dark "
    "slate table with soft warm light. The dish fills the frame. "
    "No text, no logos, no people, no hands."
)


def api_key() -> str:
    key = os.environ.get("OPENAI_API_KEY")
    if key:
        return key
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("OPENAI_API_KEY="):
                return line.split("=", 1)[1].strip().strip("\"'")
    sys.exit("OPENAI_API_KEY is not set and was not found in .env")


def prompt_for(item: dict) -> str:
    return f"{item['name']}: {item['description']} {STYLE}"


def generate(item: dict, key: str) -> str:
    body = json.dumps(
        {"model": MODEL, "prompt": prompt_for(item), "size": SIZE, "quality": QUALITY, "n": 1}
    ).encode()
    request = urllib.request.Request(
        "https://api.openai.com/v1/images/generations",
        data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            data = json.load(response)
    except urllib.error.HTTPError as error:
        return f"FAILED {item['id']}: HTTP {error.code} {error.read().decode()[:300]}"
    except Exception as error:  # network errors, timeouts
        return f"FAILED {item['id']}: {error}"
    (OUT / f"{item['id']}.png").write_bytes(base64.b64decode(data["data"][0]["b64_json"]))
    return f"ok     {item['id']}"


def main() -> None:
    args = sys.argv[1:]
    force = "--force" in args
    wanted = [a for a in args if not a.startswith("--")]

    menu = json.loads(MENU.read_text())
    unknown = set(wanted) - {item["id"] for item in menu["items"]}
    if unknown:
        sys.exit(f"Not in the menu: {', '.join(sorted(unknown))}")

    OUT.mkdir(parents=True, exist_ok=True)
    todo = [
        item
        for item in menu["items"]
        if (not wanted or item["id"] in wanted)
        and (force or not (OUT / f"{item['id']}.png").exists())
    ]
    key = api_key()
    with ThreadPoolExecutor(max_workers=4) as pool:
        for line in pool.map(lambda item: generate(item, key), todo):
            print(line, flush=True)

    for item in menu["items"]:
        if (OUT / f"{item['id']}.png").exists():
            item["image"] = f"data/menu_images/{item['id']}.png"
    MENU.write_text(json.dumps(menu, indent=2, ensure_ascii=False) + "\n")
    done = sum(1 for item in menu["items"] if "image" in item)
    print(f"{done} of {len(menu['items'])} items have an image")


if __name__ == "__main__":
    main()
