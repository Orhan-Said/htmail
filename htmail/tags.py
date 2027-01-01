"""The words presets are tagged with, and what may be a tag.

FACETS is the only list of them. The page draws its filters from it, the
feed builder refuses a word that is not in it, and the MCP server names it
to the model.

Tags reach htmail from three places. The ones on a built-in preset ship with
it. The ones on a feed preset are untrusted and only for show, so clean()
drops what is malformed and never raises. The person's own are typed by
hand, so own_tag() says what is wrong with one.
"""
import re
import unicodedata

FACETS = (
    ("type", "Type", (
        "invitation", "greeting", "congratulations", "thank-you",
        "announcement", "offer", "newsletter", "guide", "reminder", "notice",
        "confirmation", "letter", "outreach", "follow-up", "receipt")),
    ("for", "For", (
        "personal", "business", "team", "shop", "restaurant", "charity",
        "community", "school", "kids", "grown-ups")),
    ("picture", "Picture", (
        "flowers", "food", "drinks", "animals", "nature", "gifts", "lights",
        "buildings", "objects")),
    ("style", "Style", ("illustrated", "plain", "elegant", "playful")),
    ("background", "Background", ("dark", "light")),
    # The colour of the background, not of the pictures on it.
    ("color", "Color", (
        "red", "orange", "yellow", "green", "blue", "purple", "pink",
        "brown", "gray", "white")),
)
FACET_OF = {tag: key for key, _, words in FACETS for tag in words}
KNOWN = frozenset(FACET_OF)

TAG = re.compile(r"\A[a-z0-9]+(?:-[a-z0-9]+)*\Z")
MAX_TAG = 32
MAX_TAGS = 16

MAX_OWN_TAG = 40
MAX_OWN_TAGS = 20

_HYPHENATED = frozenset({"follow-up", "grown-ups"})
# Direction overrides: one in a tag would turn the text after it around.
_BIDI = frozenset("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
# Both capitals and both small forms of i are one letter here. Unicode
# lowers I to i, which parts the Azerbaijani and Turkish IŞIQ from ışıq.
_ONE_I = str.maketrans({"İ": "i", "I": "i", "ı": "i"})


# Letters and symbols that are drawn as nothing: Hangul fillers and the empty
# Braille pattern.
_BLANK = frozenset("\u115f\u1160\u3164\uffa0\u2800")
# Normalizing far more characters than this takes seconds.
_LONG = 1000


class TagError(ValueError):
    pass


def label(tag: str) -> str:
    """A tag as people read it: "Thank you", "Follow-up"."""
    words = tag if tag in _HYPHENATED else tag.replace("-", " ")
    return words[:1].upper() + words[1:]


def vocabulary() -> list[dict]:
    """FACETS as the page receives it."""
    return [{"key": key, "label": title,
             "tags": [{"tag": tag, "label": label(tag)} for tag in words]}
            for key, title, words in FACETS]


def clean(raw) -> list[str]:
    """The well-formed tags in `raw`, in order, each once, MAX_TAGS at most.

    A tag this version does not know is kept: a newer feed may have it.
    """
    if not isinstance(raw, list):
        return []
    formed = [tag for tag in raw if isinstance(tag, str)
              and len(tag) <= MAX_TAG and TAG.match(tag)]
    return list(dict.fromkeys(formed))[:MAX_TAGS]


def own_tag(typed) -> str:
    """One of the person's own tags as it is kept. Any language, with the
    spaces tidied and invisible control characters left out."""
    if not isinstance(typed, str):
        raise TagError("a tag must be text")
    too_long = TagError(f"a tag can have at most {MAX_OWN_TAG} characters")
    if len(typed) > _LONG:
        raise too_long
    spaced = " ".join(unicodedata.normalize("NFC", typed).split())
    visible = "".join(c for c in spaced if c not in _BIDI
                      and unicodedata.category(c) not in ("Cc", "Cs"))
    kept = " ".join(visible.split())
    # Joiners belong inside a word in Persian, and alone they are nothing.
    # Neither is an accent with no letter to be on.
    if all(c in _BLANK or unicodedata.category(c) == "Cf"
           or unicodedata.category(c)[0] in "ZM" for c in kept):
        raise TagError("a tag cannot be empty")
    if len(kept) > MAX_OWN_TAG:
        raise too_long
    return kept


def own_key(tag: str) -> str:
    """What two spellings of one tag share. Capitals do not make another, and
    neither does an accent written apart from its letter."""
    whole = tag if len(tag) > _LONG else unicodedata.normalize("NFC", tag)
    return whole.translate(_ONE_I).lower()


def changed_own(current: list[str], *, add=(), remove=()) -> list[str]:
    """`current` without `remove`, then with `add`. Raises TagError."""
    if not all(isinstance(given, list | tuple) for given in (add, remove)):
        raise TagError("tags must be a list")
    gone = {own_key(tag) for tag in remove if isinstance(tag, str)}
    kept: dict[str, str] = {}
    for tag in [*(t for t in current if own_key(t) not in gone),
                *map(own_tag, add)]:
        kept.setdefault(own_key(tag), tag)
    if add and len(kept) > MAX_OWN_TAGS:
        raise TagError(
            f"a preset can have at most {MAX_OWN_TAGS} tags of your own")
    return list(kept.values())
