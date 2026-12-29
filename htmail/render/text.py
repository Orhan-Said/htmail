"""The text/plain alternative, generated from the same tree as the HTML.

Generating it is the point: a hand-maintained .txt twin drifts, this cannot.
"""
import textwrap

from htmail.render.blocks import NETWORK_LABELS
from htmail.render.document import iter_blocks
from htmail.render.inline import strip_inline

WRAP_WIDTH = 72


def _wrap(text: str, indent: str = "") -> str:
    wrapper = textwrap.TextWrapper(
        width=WRAP_WIDTH,
        break_long_words=False,   # never split a URL
        break_on_hyphens=False,
        initial_indent=indent,
        subsequent_indent=" " * len(indent),
    )
    return "\n".join(wrapper.wrap(text)) if text.strip() else ""


def _block_text(block: dict) -> str:
    kind = block["type"]

    if kind == "heading":
        return strip_inline(block["text"]).upper()
    if kind in ("paragraph", "smallprint"):
        return _wrap(strip_inline(block["text"]))
    if kind == "button":
        return f'{block["label"]}: {block["href"]}'
    if kind == "image":
        alt = f'[{block["alt"]}]' if block["alt"] else ""
        if block["href"]:
            # The link is the part a reader can act on; never drop it.
            return f'{alt} ({block["href"]})' if alt else block["href"]
        return alt
    if kind == "divider":
        return "-" * 40
    if kind == "list":
        lines = []
        for i, item in enumerate(block["items"], start=1):
            marker = f"{i}. " if block["ordered"] else "- "
            lines.append(_wrap(strip_inline(item), indent=marker))
        return "\n".join(lines)
    if kind == "quote":
        body = _wrap(strip_inline(block["text"]), indent="> ")
        return f'{body}\n  -- {block["cite"]}' if block["cite"] else body
    if kind == "signature":
        fields = [block["name"]]
        role = " / ".join(f for f in (block["title"], block["company"]) if f)
        fields += [f for f in (role, block["email"], block["phone"],
                               block["url"]) if f]
        return "\n".join(fields)
    if kind == "social":
        return "\n".join(
            f'{NETWORK_LABELS[l["network"]]}: {l["href"]}'
            for l in block["links"]
        )
    if kind == "linkrow":
        return "\n".join(f'{l["label"]}: {l["href"]}' for l in block["links"])
    if kind == "spacer":
        return ""
    raise AssertionError(f"no text form for block type {kind!r}")


def render_text(doc: dict) -> str:
    chunks = [_block_text(block) for _, block in iter_blocks(doc)]
    body = "\n\n".join(chunk for chunk in chunks if chunk)
    return f"{body}\n" if body else ""
