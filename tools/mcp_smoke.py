"""Launch an htmail-mcp command over stdio and check it answers.

    python tools/mcp_smoke.py /path/to/htmail-mcp

Speaks to the server the way an MCP host does: a subprocess on stdin and
stdout, over both protocol generations. Checks that every tool is listed,
the nineteen built-in presets load, and a preview renders. Sends nothing.
Exits non-zero, saying what was wrong, on any failure.
"""
import json
import os
import sys

import anyio
from mcp import Client, StdioServerParameters

TOOLS = ["get_preset", "list_accounts", "list_elements", "list_presets",
         "message_details", "preview_email", "save_preset", "send_email"]


def _json(result, tool):
    if result.is_error:
        raise SystemExit(f"{tool} failed: {result.content[0].text}")
    return json.loads(result.content[0].text)


async def check(command: str, mode: str) -> None:
    params = StdioServerParameters(command=command, env=dict(os.environ))
    async with Client(params, mode=mode) as client:
        names = sorted(t.name for t in (await client.list_tools()).tools)
        if names != TOOLS:
            raise SystemExit(f"[{mode}] tools were {names}, expected {TOOLS}")
        presets = _json(await client.call_tool("list_presets", {}),
                        "list_presets")["presets"]
        builtin = [p for p in presets if p["source"] == "builtin"]
        if len(builtin) != 19:
            raise SystemExit(f"[{mode}] {len(builtin)} built-in presets, "
                             "expected 19")
        document = _json(await client.call_tool(
            "get_preset", {"preset_id": "builtin:newsletter"}),
            "get_preset")["document"]
        preview = _json(await client.call_tool(
            "preview_email", {"document": document}), "preview_email")
        if not preview["text"].strip():
            raise SystemExit(f"[{mode}] the preview had no text")
    print(f"[{mode}] {len(names)} tools, {len(builtin)} built-in presets, "
          f"preview at {preview['html_path']}")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    for mode in ("auto", "legacy"):
        anyio.run(check, sys.argv[1], mode)


if __name__ == "__main__":
    main()
