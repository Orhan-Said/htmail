"""The htmail-mcp command.

The MCP SDK is an optional extra, but the command is installed either way,
so `pipx install htmail` alone gives a htmail-mcp that cannot start. Without
this launcher that showed up as an import traceback. It now prints one line
naming what to install. It writes to stderr only: an MCP client reads stdout
as the protocol channel.

Only a missing SDK (mcp, or pydantic, which it brings) gets that line. Any
other missing module is a real bug and keeps its traceback.
"""
import sys

SDK_MISSING = ('htmail-mcp needs the MCP SDK, an optional extra. Install it '
               'with: pipx install --force "htmail[mcp]" '
               '(or pip install "htmail[mcp]")')

_SDK_PACKAGES = {"mcp", "pydantic"}


def main() -> None:
    try:
        from htmail.mcp_server.server import main as serve
    except ModuleNotFoundError as exc:
        if (exc.name or "").split(".")[0] not in _SDK_PACKAGES:
            raise
        print(SDK_MISSING, file=sys.stderr)
        raise SystemExit(1) from None
    serve()


if __name__ == "__main__":
    main()
