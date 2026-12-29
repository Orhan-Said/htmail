"""The element catalogue the MCP server hands to a model.

It is generated from the same SPECS the validator enforces, so these tests
pin what a model is told against what the validator will accept.
"""
from htmail.mcp_server.elements import catalogue
from htmail.render.blocks import BLOCK_TYPES, validate_block
from htmail.render.document import validate_document


def test_lists_every_element_in_validator_order():
    assert list(catalogue()["elements"]) == list(BLOCK_TYPES)
    assert len(BLOCK_TYPES) == 12


def test_required_fields_carry_no_default():
    fields = catalogue()["elements"]["button"]["fields"]
    assert fields["label"] == {"required": True, "accepts": "text"}
    assert fields["href"] == {"required": True,
                              "accepts": "an https: or mailto: URL"}
    assert fields["align"] == {"required": False, "default": "center",
                               "accepts": "left or center"}


def test_optional_fields_show_their_default():
    fields = catalogue()["elements"]["spacer"]["fields"]
    assert fields["height"] == {"required": False, "default": 24,
                                "accepts": "an integer from 8 to 96 (pixels)"}


def test_social_networks_are_spelled_out():
    accepts = catalogue()["elements"]["social"]["fields"]["links"]["accepts"]
    assert accepts == ("a list of {network, href}; network is one of "
                       "github, linkedin, x, mastodon, instagram, youtube, "
                       "bluesky, website")


def test_images_are_described_as_https_only():
    # cid: images exist, but only the app can attach the image they name.
    src = catalogue()["elements"]["image"]["fields"]["src"]
    assert src == {"required": True, "accepts": "an https: image URL"}


def test_theme_describes_defaults_and_bounds():
    theme = catalogue()["theme"]
    assert theme["width"] == {"default": 600,
                              "accepts": "an integer from 480 to 800 (pixels)"}
    assert theme["font"] == {"default": "system",
                             "accepts": "mono, serif or system"}
    assert theme["accent"] == {"default": "#1a56db",
                               "accepts": "a #rrggbb colour"}


def test_document_shape_names_the_three_zones():
    shape = catalogue()["document"]
    assert shape["zones"] == ["header", "body", "footer"]
    assert shape["version"] == 1


def test_the_example_document_validates():
    example = catalogue()["example"]
    assert validate_document(example)["subject"] == example["subject"]


def test_every_example_block_type_is_a_real_one():
    example = catalogue()["example"]
    for zone in ("header", "body", "footer"):
        for i, block in enumerate(example[zone]["blocks"]):
            validate_block(block, f"{zone}.blocks[{i}]")


def test_inline_markup_is_documented():
    assert catalogue()["inline_markup"] == (
        "Text fields accept **bold**, *italic* and [label](url) links. "
        "Links must be https: or mailto:.")
