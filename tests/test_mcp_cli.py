"""htmail-mcp started without the optional MCP SDK.

pipx install htmail puts htmail-mcp on PATH whether or not the mcp extra came
with it. Without the SDK the command used to die with an import traceback.
It now says, in one line on stderr, what to install. stdout stays empty,
because an MCP client reads stdout as the protocol channel.

These tests must run without mcp installed, so nothing here imports it.
"""
import subprocess
import sys
import tomllib

import pytest

from tests.paths import REPO_ROOT

SDK_MISSING = ('htmail-mcp needs the MCP SDK, an optional extra. Install it '
               'with: pipx install --force "htmail[mcp]" '
               '(or pip install "htmail[mcp]")')

with open(REPO_ROOT / "pyproject.toml", "rb") as _handle:
    PYPROJECT = tomllib.load(_handle)


def run_launcher(block: str) -> subprocess.CompletedProcess:
    """Start the launcher in a fresh interpreter with one module unimportable.

    A None entry in sys.modules makes importing that module raise
    ModuleNotFoundError, which is what a missing package looks like.
    """
    code = (f"import sys; sys.modules[{block!r}] = None; "
            "from htmail.mcp_server.cli import main; main()")
    return subprocess.run([sys.executable, "-c", code], cwd=REPO_ROOT,
                          capture_output=True, text=True, timeout=60,
                          check=False)


def test_without_the_sdk_it_says_what_to_install():
    result = run_launcher(block="mcp")
    assert result.returncode == 1
    assert result.stderr == SDK_MISSING + "\n"
    assert result.stdout == ""


def test_other_missing_modules_are_not_hidden():
    """Only the SDK gets the friendly line. A module of htmail's own going
    missing is a bug, and its traceback must still show."""
    pytest.importorskip("mcp")
    result = run_launcher(block="htmail.render.text")
    assert result.returncode != 0
    assert "ModuleNotFoundError" in result.stderr
    assert SDK_MISSING not in result.stderr


def test_the_entry_point_is_the_launcher():
    assert PYPROJECT["project"]["scripts"]["htmail-mcp"] == (
        "htmail.mcp_server.cli:main")
