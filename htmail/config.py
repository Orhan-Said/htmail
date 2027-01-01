"""Filesystem locations. HTMAIL_HOME overrides the default for tests."""
import os
from pathlib import Path

# Beside this file, inside the installed package. The bundled presets and the
# UI travel with the code as package data, so a pip install finds them in the
# same place a checkout does.
PACKAGE_ROOT = Path(__file__).resolve().parent

VERSION = "0.1.1"

# Where extra presets come from. Overridable so forks, and the test suite,
# never touch the real endpoint.
DEFAULT_FEED_URL = "https://orhansaid.com/htmail/presets/index.json"


def home() -> Path:
    override = os.environ.get("HTMAIL_HOME")
    return Path(override) if override else Path.home() / ".htmail"


def _private(path: Path) -> Path:
    """Create a directory only this user can enter.

    Saved presets are drafts of the user's mail; under a default umask they
    landed at 0755 and any local account could read them.
    """
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        if path.stat().st_mode & 0o077:
            path.chmod(0o700)     # pre-existing directory from an older run
    except OSError:
        pass
    return path


def presets_dir() -> Path:
    """Built-in presets, read-only, shipped with the package."""
    return PACKAGE_ROOT / "presets"


def user_presets_dir() -> Path:
    _private(home())
    return _private(home() / "presets")


def data_dir() -> Path:
    """The data directory itself, created private. Every htmail process on
    it takes one lock on this directory before changing shared files."""
    return _private(home())


def accounts_path() -> Path:
    return data_dir() / "accounts.json"


def keychain_pending_path() -> Path:
    """Names of keychain entries whose delete failed, to try again."""
    return data_dir() / "keychain_pending.json"


def message_ids_path() -> Path:
    """The Message-IDs htmail made for drafts, and which account made each."""
    return data_dir() / "message_ids.json"


def preset_marks_path() -> Path:
    """Which presets are favorites, and what presets are tagged with."""
    return data_dir() / "preset_marks.json"


def remote_presets_dir() -> Path:
    """Presets downloaded from the feed. Kept apart from the user's own so a
    feed update can never overwrite something they wrote."""
    _private(home())
    return _private(home() / "remote")


def previews_dir() -> Path:
    """Rendered HTML the MCP server writes so the user can look before a
    send. It is the user's mail, so it is as private as their drafts."""
    _private(home())
    return _private(home() / "previews")


def feed_cache_path() -> Path:
    return _private(home()) / "feed.json"


def feed_settings_path() -> Path:
    """Whether to check for presets by itself. Apart from feed.json, which
    htmail 0.1.0 writes too, and without the lock."""
    return _private(home()) / "feed_settings.json"


def feed_url() -> str:
    return os.environ.get("HTMAIL_PRESET_FEED", DEFAULT_FEED_URL)
