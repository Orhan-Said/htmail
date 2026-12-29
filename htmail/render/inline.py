"""The inline markup subset: **bold**, *italic*, [label](url).

Escaping happens before the markup pass, never after. Reversing that order
would let a crafted link label reintroduce markup.
"""
import html
import re
from urllib.parse import urlparse

LINK_SCHEMES = frozenset({"https", "mailto"})
IMAGE_SCHEMES = frozenset({"https", "cid"})

MAX_URL = 2048

# The URL portion is bounded. Unbounded, "[a](" repeated makes each "[" scan
# the whole remaining string for a ")" that never comes -- quadratic, and a
# 256KB preset pinned the CPU for over a minute. (% rather than an f-string
# keeps the pattern's own {m,n} braces readable.)
_LINK = re.compile(r"\[([^\]]{1,500})\]\(([^)\s]{1,%d})\)" % MAX_URL)  # noqa: UP031
# An emphasis marker must hug its content: "*a*" is emphasis, "2 * 3 * 4" is
# arithmetic. Without the whitespace guards the second one becomes an <em>.
_BOLD = re.compile(r"\*\*(?!\s)(.+?)(?<!\s)\*\*", re.DOTALL)
_ITALIC = re.compile(r"(?<!\*)\*(?!\*)(?!\s)([^*]+?)(?<!\s)(?<!\*)\*(?!\*)")


class InvalidURL(ValueError):
    pass


def validate_url(raw: str, *, schemes: frozenset) -> str:
    """Return the validated URL, or raise. The value returned is the one that
    was checked -- never the raw input -- so nothing unvalidated can slip past
    on the way out."""
    candidate = raw.strip()
    if candidate.startswith("//"):
        raise InvalidURL(
            f"{raw!r} is protocol-relative; use an absolute https:// URL"
        )
    parsed = urlparse(candidate)
    scheme = parsed.scheme.lower()
    if scheme not in schemes:
        allowed = " or ".join(sorted(schemes))
        raise InvalidURL(
            f"{raw!r} uses the {scheme or 'missing'} scheme; only {allowed} "
            "is allowed here"
        )
    # "https:evil" parses with the right scheme but has no host, so it becomes
    # a relative reference with no base document to resolve against -- a link
    # that silently goes nowhere. mailto: and cid: carry their target in the
    # path instead, so they are checked for that.
    if scheme == "https" and not parsed.netloc:
        raise InvalidURL(f"{raw!r} has no host; write it as https://example.com")
    if scheme in ("mailto", "cid") and not parsed.path:
        raise InvalidURL(f"{raw!r} is missing the part after {scheme}:")
    # A mailto target carries its parameters in the query, and "bcc=" there
    # silently blind-copies whoever wrote the link into the recipient's reply.
    # blocks.ADDRESS refuses this on the signature email field and says why;
    # every other href reaches mailto: through here, so it was accepted on
    # buttons, link rows, image links and inline [label](mailto:...) links.
    if scheme == "mailto" and parsed.query:
        raise InvalidURL(
            f"{raw!r} carries mailto parameters; write it as "
            "mailto:someone@example.com")
    return candidate


def _emphasis(escaped: str) -> str:
    out = _BOLD.sub(r"<strong>\1</strong>", escaped)
    return _ITALIC.sub(r"<em>\1</em>", out)


def render_inline(text: str, *, link_style: str = "") -> str:
    escaped = html.escape(text, quote=True)
    style = f' style="{link_style}"' if link_style else ""
    out, cursor = [], 0
    for match in _LINK.finditer(escaped):
        out.append(_emphasis(escaped[cursor:match.start()]))
        label = _emphasis(match.group(1))
        # The href was escaped along with everything else; validate the real
        # URL, then re-escape it for the attribute.
        url = validate_url(html.unescape(match.group(2)), schemes=LINK_SCHEMES)
        href = html.escape(url, quote=True)
        out.append(f'<a href="{href}"{style}>{label}</a>')
        cursor = match.end()
    out.append(_emphasis(escaped[cursor:]))
    return "".join(out)


def strip_inline(text: str) -> str:
    """Markup removed for the text/plain alternative. Not escaped."""
    out = _LINK.sub(r"\1 (\2)", text)
    out = _BOLD.sub(r"\1", out)
    return _ITALIC.sub(r"\1", out)


# Looser than _LINK -- no whitespace exclusion, and far wider length bounds --
# so validation always inspects a SUPERSET of what rendering will linkify.
#
# Bounded, though. Unbounded "[^\]]*" made this scanner quadratic in its own
# right: every "[" scanned the whole remaining string for a "]" that never
# came. These bounds sit well above the strict pattern's 500/2048 while
# keeping the scan linear.
MAX_LABEL_SCAN = 4_000
MAX_URL_SCAN = 8_192
_LINK_ANY = re.compile(
    r"\[[^\]]{0,%d}\]\(([^)]{0,%d})\)" % (MAX_LABEL_SCAN, MAX_URL_SCAN),  # noqa: UP031
    re.DOTALL)


def link_urls(text: str) -> list[str]:
    """Every URL that looks like inline markup in `text`.

    Validation needs this: a [label](url) link lives inside a text field, so
    field-level href checking never sees it. Without this a javascript: link
    in a paragraph passed validation, reached disk, and only failed later at
    render time.
    """
    import html as _html
    return [_html.unescape(m.group(1)) for m in _LINK_ANY.finditer(text)
            if m.group(1).strip()]
