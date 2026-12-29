import pytest

from htmail.render.blocks import BLOCK_TYPES, BlockError, validate_block


def v(raw):
    return validate_block(raw, "body.blocks[0]")


def test_all_twelve_types_are_registered():
    assert set(BLOCK_TYPES) == {
        "heading", "paragraph", "button", "image", "divider", "list",
        "quote", "signature", "social", "spacer", "linkrow", "smallprint",
    }


def test_unknown_type_rejected_with_path():
    with pytest.raises(BlockError) as e:
        v({"id": "a", "type": "carousel"})
    assert e.value.path == "body.blocks[0].type"


def test_missing_id_rejected():
    with pytest.raises(BlockError) as e:
        v({"type": "paragraph", "text": "x"})
    assert e.value.path == "body.blocks[0].id"


def test_defaults_are_filled():
    block = v({"id": "a", "type": "heading", "text": "Hi"})
    assert block["level"] == 1
    assert block["align"] == "left"


def test_heading_level_must_be_1_or_2():
    with pytest.raises(BlockError) as e:
        v({"id": "a", "type": "heading", "text": "x", "level": 3})
    assert e.value.path == "body.blocks[0].level"


def test_align_must_be_known():
    with pytest.raises(BlockError) as e:
        v({"id": "a", "type": "paragraph", "text": "x", "align": "justify"})
    assert e.value.path == "body.blocks[0].align"


def test_button_href_is_validated():
    with pytest.raises(BlockError) as e:
        v({"id": "a", "type": "button", "label": "Go", "href": "javascript:x"})
    assert e.value.path == "body.blocks[0].href"


def test_image_accepts_cid():
    block = v({"id": "a", "type": "image", "src": "cid:x", "alt": "x"})
    assert block["src"] == "cid:x"


def test_image_rejects_http():
    with pytest.raises(BlockError) as e:
        v({"id": "a", "type": "image", "src": "http://e.com/a.png", "alt": ""})
    assert e.value.path == "body.blocks[0].src"


def test_list_items_must_be_strings():
    with pytest.raises(BlockError) as e:
        v({"id": "a", "type": "list", "items": ["ok", 3]})
    assert e.value.path == "body.blocks[0].items[1]"


def test_social_link_href_validated_per_entry():
    with pytest.raises(BlockError) as e:
        v({"id": "a", "type": "social",
           "links": [{"network": "github", "href": "https://g.com"},
                     {"network": "x", "href": "data:x"}]})
    assert e.value.path == "body.blocks[0].links[1].href"


def test_social_network_must_be_known():
    with pytest.raises(BlockError) as e:
        v({"id": "a", "type": "social",
           "links": [{"network": "myspace", "href": "https://g.com"}]})
    assert e.value.path == "body.blocks[0].links[0].network"


@pytest.mark.parametrize("height", [7, 97, "20"])
def test_spacer_height_bounds(height):
    with pytest.raises(BlockError) as e:
        v({"id": "a", "type": "spacer", "height": height})
    assert e.value.path == "body.blocks[0].height"


def test_signature_requires_name():
    with pytest.raises(BlockError) as e:
        v({"id": "a", "type": "signature", "title": "CTO"})
    assert e.value.path == "body.blocks[0].name"


def test_signature_optional_fields_default_empty():
    block = v({"id": "a", "type": "signature", "name": "Orhan"})
    assert block["title"] == ""
    assert block["company"] == ""


def test_validation_does_not_mutate_input():
    raw = {"id": "a", "type": "heading", "text": "Hi"}
    validate_block(raw, "body.blocks[0]")
    assert "level" not in raw
