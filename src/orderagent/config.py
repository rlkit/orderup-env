"""Paths and settings read from the environment (and .env at the repo root)."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MENU_PATH = ROOT / "data" / "menu.json"
EPISODES_DIR = ROOT / "data" / "episodes"
SFT_DIR = ROOT / "data" / "sft"

# The agent and the customer are each any model behind an OpenAI-compatible chat endpoint.
# Nothing is assumed about where they are hosted: the endpoint, model and key of each side
# come from the settings below, so a key is only ever sent to the endpoint it was set for.
#   AGENT_BASE_URL     AGENT_MODEL     AGENT_API_KEY
#   CUSTOMER_BASE_URL  CUSTOMER_MODEL  CUSTOMER_API_KEY
LOCAL_HOSTS = ("http://localhost", "http://127.0.0.1")


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Copy KEY=VALUE lines from .env into os.environ without overriding it."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def setting(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value else default


def endpoint(side: str, base_url: str | None = None, model: str | None = None) -> tuple[str, str, str]:
    """(base_url, model, key) for "AGENT", "CUSTOMER" or "CHAT_AGENT"; exits with what is missing."""
    base_url = base_url or setting(f"{side}_BASE_URL")
    model = model or setting(f"{side}_MODEL")
    key = setting(f"{side}_API_KEY")
    if not key and base_url and base_url.startswith(LOCAL_HOSTS):
        key = "none"  # a model server on this machine needs no key
    missing = [name for name, value in ((f"{side}_BASE_URL", base_url), (f"{side}_MODEL", model),
                                        (f"{side}_API_KEY", key)) if not value]
    if missing:
        raise SystemExit(f"Set {', '.join(missing)} in the environment or in .env.")
    return base_url, model, key
