"""Paths and local settings. The API key is read here and never printed."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "arch.db"
SETTINGS_PATH = DATA_DIR / "settings.json"
ENV_PATH = ROOT / ".env"
DOWNLOADS_KEY = Path.home() / "Downloads" / "api.txt"

DEFAULT_MODEL = "gemini-3.8-flash"

DOC_KINDS = [
    ("brief", "Project brief"),
    ("requirements", "Requirements"),
    ("architecture", "Architecture"),
    ("design", "Design notes"),
    ("api", "API plan"),
    ("decisions", "Decisions"),
    ("notes", "Notes"),
]


def _clean(value: str) -> str:
    return value.strip().strip('"').strip("'")


def _key_from_env_file(path: Path) -> tuple[str, str]:
    key = ""
    model = ""
    if not path.exists():
        return key, model
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        value = _clean(value)
        if name in {"GEMINI_API_KEY", "GOOGLE_API_KEY"} and value:
            key = value
        elif name == "GEMINI_MODEL" and value:
            model = value
    return key, model


def _key_from_downloads(path: Path) -> str:
    if not path.exists():
        return ""
    raw = path.read_text(encoding="utf-8", errors="replace").strip()
    if not raw:
        return ""
    lines = [line.strip() for line in raw.splitlines() if line.strip() and not line.strip().startswith("#")]
    if not lines:
        return ""
    if any("=" in line for line in lines):
        for line in lines:
            if "=" not in line:
                continue
            name, value = line.split("=", 1)
            if any(word in name.lower() for word in ("key", "gemini", "token")):
                cleaned = _clean(value)
                if cleaned:
                    return cleaned
    return _clean(lines[0])


def load_api_key() -> str:
    key, _model = _key_from_env_file(ENV_PATH)
    if key:
        return key
    return _key_from_downloads(DOWNLOADS_KEY)


def key_source() -> str:
    key, _model = _key_from_env_file(ENV_PATH)
    if key:
        return "project .env"
    if _key_from_downloads(DOWNLOADS_KEY):
        return "Downloads\\api.txt"
    return ""


def save_api_key(key: str, model: str | None = None) -> None:
    cleaned = _clean(key)
    if not cleaned:
        return
    chosen = (model or load_model()).strip() or DEFAULT_MODEL
    ENV_PATH.write_text(
        f"GEMINI_API_KEY={cleaned}\nGEMINI_MODEL={chosen}\n",
        encoding="utf-8",
    )
    save_model(chosen)


def copy_downloads_key() -> bool:
    """Copy Downloads\\api.txt into the project .env when .env has no key yet."""
    existing, _model = _key_from_env_file(ENV_PATH)
    if existing:
        return False
    downloaded = _key_from_downloads(DOWNLOADS_KEY)
    if not downloaded:
        return False
    save_api_key(downloaded)
    return True


def load_model() -> str:
    _key, model = _key_from_env_file(ENV_PATH)
    if model:
        return model
    if SETTINGS_PATH.exists():
        try:
            saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8")).get("model") or ""
        except (OSError, json.JSONDecodeError):
            saved = ""
        if saved.strip():
            return saved.strip()
    return DEFAULT_MODEL


def save_model(model: str) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"model": model.strip() or DEFAULT_MODEL}
    SETTINGS_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
