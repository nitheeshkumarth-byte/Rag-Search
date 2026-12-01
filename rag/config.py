"""Load API settings from the working directory and process environment."""

from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    port: int
    data_directory: Path
    ollama_enabled: bool
    bind_host: str
    roles_file: Path | None = None
    database_url: str | None = None
    identities_file: Path | None = None

    @classmethod
    def from_environment(cls, *, port=None):
        workspace = Path.cwd()
        load_dotenv(workspace / ".env", override=False)
        try:
            port = port if port is not None else int(os.environ.get("SEARCH_PORT", "8775"))
        except ValueError:
            raise ValueError("SEARCH_PORT must be an integer from 1 to 65535.") from None
        if not 1 <= port <= 65535:
            raise ValueError("Search port must be an integer from 1 to 65535.")

        ollama_setting = os.environ.get("SEARCH_ENABLE_OLLAMA", "true").strip().lower()
        if ollama_setting not in {"true", "false"}:
            raise ValueError("SEARCH_ENABLE_OLLAMA must be true or false.")

        bind_host = os.environ.get("SEARCH_BIND_HOST", "127.0.0.1").strip()
        if bind_host not in {"127.0.0.1", "0.0.0.0"}:
            raise ValueError("SEARCH_BIND_HOST must be 127.0.0.1 or 0.0.0.0.")
        data_directory = workspace / Path(os.environ.get("SEARCH_DATA_DIR", "data") or "data").expanduser()
        roles_setting = os.environ.get("SEARCH_ROLES_FILE", "").strip()
        roles_file = (workspace / Path(roles_setting).expanduser()).resolve() if roles_setting else None
        database_url = os.environ.get("SEARCH_DATABASE_URL", "").strip() or None
        identity_setting = os.environ.get("SEARCH_API_IDENTITIES_FILE", "").strip()
        identities_file = (workspace / Path(identity_setting).expanduser()).resolve() if identity_setting else None
        return cls(port, data_directory.resolve(), ollama_setting == "true", bind_host, roles_file,
                   database_url, identities_file)
