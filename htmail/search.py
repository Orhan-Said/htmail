"""Finding presets by words and tags.

The page does this in static/filter.js as the person types. The rules are
the same in both: capitals and accents make no difference, and every word
must be somewhere in the name, the description or the tags. Tags of one
facet widen the search, and tags of different facets narrow it.

One thing differs. The page has a facet for the person's own tags, so their
"Red" and the color red are two choices there. Here a tag is only a word, and
finds the presets that have it either way.
"""
import unicodedata

from htmail import tags as vocabulary

# Letters that Unicode does not take apart into a plain one and an accent.
_PLAIN = str.maketrans({
    "ı": "i", "ə": "e", "ß": "ss", "ł": "l", "ø": "o", "đ": "d", "ð": "d",
    "þ": "th", "æ": "ae", "œ": "oe", "ς": "σ"})


def _without_marks(text: str) -> str:
    return "".join(c for c in text
                   if not unicodedata.category(c).startswith("M"))


def fold(text: str) -> str:
    """`text` as it is compared: "Şəkərbura" becomes "sekerbura".

    The marks go before the text is taken apart as well as after. Putting a
    long run of them in order takes time that grows with its square, and a
    feed can send one of 128,000.
    """
    apart = unicodedata.normalize("NFKD", _without_marks(text))
    return _without_marks(apart).lower().translate(_PLAIN)


def _haystack(entry: dict) -> str:
    return fold("\n".join([
        str(entry["name"]), str(entry["description"]), *entry["tags"],
        *map(vocabulary.label, entry["tags"]), *entry["own_tags"]]))


def _key(tag: str) -> str:
    """"Thank you" and "thank-you" are one tag to whoever asks for it, when
    it comes with a preset. Of the person's own, "Q 1" and "Q-1" are two."""
    return vocabulary.own_key(tag).replace("-", " ")


_FACETS = {_key(tag): facet for tag, facet in vocabulary.FACET_OF.items()}


def _keys(entry: dict) -> set[tuple[str, str]]:
    """What an entry's tags are found by, and which kind each one is."""
    return ({("given", _key(tag)) for tag in entry["tags"]}
            | {("own", vocabulary.own_key(tag)) for tag in entry["own_tags"]})


def _by_facet(wanted, entries) -> dict[str, set[tuple[str, str]]]:
    used = set().union(*map(_keys, entries))
    groups: dict[str, set[tuple[str, str]]] = {}
    for tag in wanted:
        given, own = ("given", _key(tag)), ("own", vocabulary.own_key(tag))
        if given[1] not in _FACETS and not {given, own} & used:
            raise ValueError(
                f"no preset is tagged {tag!r}; the tags are "
                + ", ".join(sorted(vocabulary.KNOWN)))
        facet = _FACETS.get(given[1], "more" if given in used else "own")
        groups.setdefault(facet, set()).update((given, own))
    return groups


def select(entries: list[dict], *, search: str = "", tags=(),
           favorites_only: bool = False) -> list[dict]:
    """The entries that match everything asked for, in the order given."""
    words = fold(search).split()
    facets = _by_facet(tags, entries).values()

    def matches(entry):
        text, has = _haystack(entry), _keys(entry)
        return ((entry["favorite"] or not favorites_only)
                and all(has & facet for facet in facets)
                and all(word in text for word in words))
    return [entry for entry in entries if matches(entry)]
