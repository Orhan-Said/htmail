"""One representative valid block per type, used across test modules."""
from htmail.render.blocks import validate_block

_SAMPLES = {
    "heading": {"type": "heading", "text": "Quarterly update", "level": 1},
    "paragraph": {"type": "paragraph",
                  "text": "A short **paragraph** with a [link](https://e.com)."},
    "button": {"type": "button", "label": "Read the notes",
               "href": "https://example.com/notes"},
    "image": {"type": "image", "src": "https://example.com/hero.png",
              "alt": "A chart of monthly totals"},
    "divider": {"type": "divider"},
    "list": {"type": "list", "items": ["First item", "Second **item**"]},
    "quote": {"type": "quote", "text": "It shipped on time.",
              "cite": "A colleague"},
    "signature": {"type": "signature", "name": "Orhan Said",
                  "title": "Engineer", "company": "Neroinn",
                  "email": "contact@example.com"},
    "social": {"type": "social",
               "links": [{"network": "github", "href": "https://github.com/x"},
                         {"network": "linkedin",
                          "href": "https://linkedin.com/in/x"}]},
    "spacer": {"type": "spacer", "height": 24},
    "linkrow": {"type": "linkrow",
                "links": [{"label": "Docs", "href": "https://e.com/docs"},
                          {"label": "Blog", "href": "https://e.com/blog"}]},
    "smallprint": {"type": "smallprint",
                   "text": "You are receiving this because you asked to."},
}


def sample_block(kind: str) -> dict:
    raw = {"id": f"sample-{kind}", **_SAMPLES[kind]}
    return validate_block(raw, "body.blocks[0]")
