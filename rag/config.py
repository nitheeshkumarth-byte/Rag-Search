"""Load API settings from the working directory and process environment."""

from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    port: int
    data_directory: Path
    groq_enabled: bool
    bind_host: str
    recipe_box_url: str | None

    @classmethod
    def from_environment(cls, *, port=None, enable_groq=False):
        workspace = Path.cwd()
        load_dotenv(workspace / ".env", override=False)
        try:
            port = port if port is not None else int(os.environ.get("SEARCH_PORT", "8775"))
        except ValueError:
            raise ValueError("SEARCH_PORT must be an integer from 1 to 65535.") from None
        if not 1 <= port <= 65535:
            raise ValueError("Search port must be an integer from 1 to 65535.")

        groq_setting = os.environ.get("SEARCH_ENABLE_GROQ", "false").strip().lower()
        if groq_setting not in {"true", "false"}:
            raise ValueError("SEARCH_ENABLE_GROQ must be true or false.")
        groq_enabled = enable_groq or groq_setting == "true"
        if groq_enabled and not os.environ.get("GROQ_API_KEY", "").strip():
            raise ValueError("Set GROQ_API_KEY to enable optional Groq answers.")

        bind_host = os.environ.get("SEARCH_BIND_HOST", "127.0.0.1").strip()
        if bind_host not in {"127.0.0.1", "0.0.0.0"}:
            raise ValueError("SEARCH_BIND_HOST must be 127.0.0.1 or 0.0.0.0.")
        data_directory = workspace / Path(os.environ.get("SEARCH_DATA_DIR", "data") or "data").expanduser()
        recipe_box_url = os.environ.get("RECIPE_BOX_URL", "").strip() or None
        return cls(port, data_directory.resolve(), groq_enabled, bind_host, recipe_box_url)
