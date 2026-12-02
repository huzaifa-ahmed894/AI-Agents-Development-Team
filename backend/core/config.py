"""Central settings, read from environment variables once, at call time."""
import os


def env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def env_int(name: str, default: int) -> int:
    try:
        return int(env(name, str(default)))
    except ValueError:
        return default


def env_bool(name: str, default: bool = False) -> bool:
    return env(name, "true" if default else "false").lower() in {"1", "true", "yes", "on"}


def is_production() -> bool:
    return env("ENVIRONMENT", "production").lower() == "production"


# --- limits (cost + abuse protection) -------------------------------------
MAX_MESSAGE_CHARS = 12_000          # same cap as the frontend proxy
MAX_FILES = 10
MAX_FILE_CHARS = 30_000
MAX_PATH_CHARS = 120
