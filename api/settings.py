"""Settings, all from environment variables."""
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from core.clock import clock


@dataclass(frozen=True)
class Settings:
    database_url: str
    web_origins: tuple[str, ...]
    secure_cookie: bool
    files_dir: Path = Path("files")
    today: Callable[[], date] = clock(None)

    @staticmethod
    def from_env() -> "Settings":
        return Settings(
            database_url=os.environ["API_DATABASE_URL"],
            web_origins=tuple(o.strip() for o in os.environ["WEB_ORIGINS"].split(",") if o.strip()),
            # On unless switched off by name. Only plain-HTTP localhost needs it off.
            secure_cookie=os.environ.get("INSECURE_LOCALHOST_COOKIE") != "yes",
            files_dir=Path(os.environ["FILES_DIR"]),
            today=clock(os.environ.get("DEMO_TODAY")),
        )
