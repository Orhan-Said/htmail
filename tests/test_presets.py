import json

import pytest

from htmail import config, store
from htmail.render.document import validate_document


def a_document(subject="Hi"):
    return validate_document({
        "version": 1, "subject": subject, "theme": {},
        "header": {"blocks": []},
        "body": {"blocks": [{"id": "b1", "type": "paragraph", "text": "x"}]},
        "footer": {"blocks": []},
    })


class TestIds:
    def test_parse_splits_source_and_slug(self):
        assert store.parse_id("builtin:newsletter") == ("builtin", "newsletter")
        assert store.parse_id("user:my-thing") == ("user", "my-thing")

    @pytest.mark.parametrize("bad", [
        "newsletter", "other:x", "builtin:", "user:../escape",
        "user:has space", "builtin:UPPER", "user:a/b", "remote:" + "x" * 65,
    ])
    def test_rejects_malformed_or_traversing_ids(self, bad):
        with pytest.raises(store.PresetError):
            store.parse_id(bad)

    def test_slugify(self):
        assert store.slugify("My Great Preset!") == "my-great-preset"
        assert store.slugify("  spaced  out  ") == "spaced-out"

    def test_slugify_rejects_names_with_no_usable_characters(self):
        with pytest.raises(store.PresetError):
            store.slugify("!!!")


class TestBuiltins:
    def test_nineteen_builtins_ship(self):
        builtins = [p for p in store.list_presets() if p["source"] == "builtin"]
        assert len(builtins) == 19

    def test_every_builtin_is_a_valid_document(self):
        for entry in store.list_presets():
            if entry["source"] == "builtin":
                assert store.load_preset(entry["id"])

    def test_expected_builtin_slugs(self):
        ids = {p["id"] for p in store.list_presets()}
        for slug in ("cold-outreach", "follow-up", "announcement",
                     "newsletter", "product-update", "event-invite",
                     "receipt", "intro", "portfolio", "plain"):
            assert f"builtin:{slug}" in ids

    def test_every_builtin_has_a_name_and_description(self):
        for entry in store.list_presets():
            if entry["source"] == "builtin":
                assert entry["name"]
                assert entry["description"]

    def test_builtins_cannot_be_deleted(self):
        with pytest.raises(store.PresetError, match="built-in"):
            store.delete_preset("builtin:newsletter")


class TestUserPresets:
    def test_save_then_load(self):
        entry = store.save_preset("My Thing", a_document("Saved"))
        assert entry["id"] == "user:my-thing"
        assert store.load_preset("user:my-thing")["subject"] == "Saved"

    def test_saved_preset_appears_in_the_listing_marked_user(self):
        store.save_preset("My Thing", a_document())
        entry = next(p for p in store.list_presets()
                     if p["id"] == "user:my-thing")
        assert entry["source"] == "user"

    def test_user_slug_may_shadow_a_builtin_name_without_collision(self):
        store.save_preset("Newsletter", a_document("Mine"))
        assert store.load_preset("user:newsletter")["subject"] == "Mine"
        assert store.load_preset("builtin:newsletter")["subject"] != "Mine"

    def test_delete_removes_it(self):
        store.save_preset("Temp", a_document())
        store.delete_preset("user:temp")
        with pytest.raises(store.PresetError):
            store.load_preset("user:temp")

    def test_saving_validates_the_document(self):
        with pytest.raises(store.PresetError):
            store.save_preset("Bad", {"version": 99})

    def test_recipients_are_never_saved(self):
        store.save_preset("Thing", a_document())
        raw = json.loads(
            (config.user_presets_dir() / "thing.json").read_text())
        assert "to" not in raw
        assert "cc" not in raw

    def test_missing_preset_raises(self):
        with pytest.raises(store.PresetError, match="not found"):
            store.load_preset("user:nope")


class TestSaveWithoutReplacing:
    def test_saving_over_an_existing_preset_is_refused(self):
        store.save_preset("Thing", a_document("First"), replace=False)
        with pytest.raises(store.PresetError, match="user:thing already exists"):
            store.save_preset("Thing", a_document("Second"), replace=False)
        assert store.load_preset("user:thing")["subject"] == "First"

    def test_replace_still_overwrites(self):
        store.save_preset("Thing", a_document("First"))
        store.save_preset("Thing", a_document("Second"))
        assert store.load_preset("user:thing")["subject"] == "Second"

    def test_a_refused_save_leaves_no_temporary_file(self):
        store.save_preset("Thing", a_document("First"), replace=False)
        with pytest.raises(store.PresetError):
            store.save_preset("Thing", a_document("Second"), replace=False)
        names = sorted(p.name for p in config.user_presets_dir().iterdir())
        assert names == ["thing.json"]

    def test_racing_saves_leave_exactly_one_winner(self):
        # A check-then-write let both racers report success while one
        # overwrote the other. The write itself has to refuse.
        import threading

        for round_number in range(8):
            name = f"Race {round_number}"
            start = threading.Barrier(2)
            outcomes = []

            def save(subject, name=name, start=start, outcomes=outcomes):
                start.wait()
                try:
                    store.save_preset(name, a_document(subject),
                                      replace=False)
                    outcomes.append(subject)
                except store.PresetError:
                    outcomes.append("refused")

            racers = [threading.Thread(target=save, args=(s,))
                      for s in ("A", "B")]
            for racer in racers:
                racer.start()
            for racer in racers:
                racer.join()
            winners = [o for o in outcomes if o != "refused"]
            assert len(winners) == 1, outcomes
            slug = f"user:race-{round_number}"
            assert store.load_preset(slug)["subject"] == winners[0]


class TestSaveWithoutHardLinks:
    """exFAT, FAT and some network mounts refuse link() outright."""

    @pytest.fixture(autouse=True)
    def no_links(self, monkeypatch):
        import errno
        import os

        def refuse(src, dst):
            raise OSError(errno.ENOTSUP, "Operation not supported")
        monkeypatch.setattr(os, "link", refuse)

    def test_a_new_preset_is_still_saved(self):
        store.save_preset("Thing", a_document("First"), replace=False)
        assert store.load_preset("user:thing")["subject"] == "First"

    def test_an_existing_preset_is_still_kept(self):
        store.save_preset("Thing", a_document("First"), replace=False)
        with pytest.raises(store.PresetError, match="already exists"):
            store.save_preset("Thing", a_document("Second"), replace=False)
        assert store.load_preset("user:thing")["subject"] == "First"

    def test_no_temporary_file_is_left(self):
        store.save_preset("Thing", a_document("First"), replace=False)
        names = sorted(p.name for p in config.user_presets_dir().iterdir())
        assert names == ["thing.json"]

    def test_a_failed_move_gives_the_name_back(self, monkeypatch):
        import os

        def broken(src, dst):
            raise OSError("disk went away")
        monkeypatch.setattr(os, "replace", broken)
        with pytest.raises(store.PresetError, match="disk went away"):
            store.save_preset("Thing", a_document("First"), replace=False)
        assert list(config.user_presets_dir().iterdir()) == []

    def test_other_link_errors_still_fail(self, monkeypatch):
        import errno
        import os

        def full(src, dst):
            raise OSError(errno.ENOSPC, "No space left on device")
        monkeypatch.setattr(os, "link", full)
        with pytest.raises(store.PresetError, match="No space left"):
            store.save_preset("Thing", a_document("First"), replace=False)


class TestRemotePresets:
    """Downloaded presets: a third source that shadows the bundled ones."""

    def entry(self, slug="newsletter", revision=2, name="Newsletter"):
        return {"id": slug, "name": name, "description": "From the feed.",
                "revision": revision}

    def test_installing_writes_a_loadable_preset(self):
        store.install_remote(self.entry(), a_document("From the feed"))
        assert store.load_preset("remote:newsletter")["subject"] \
            == "From the feed"

    def test_a_remote_preset_shadows_the_builtin_of_the_same_name(self):
        before = {p["id"] for p in store.list_presets()}
        assert "builtin:newsletter" in before

        store.install_remote(self.entry(), a_document())
        after = {p["id"] for p in store.list_presets()}
        assert "remote:newsletter" in after
        assert "builtin:newsletter" not in after
        # exactly one entry called Newsletter, not two
        assert len([p for p in store.list_presets()
                    if p["slug"] == "newsletter"]) == 1

    def test_shadowing_does_not_touch_other_builtins(self):
        store.install_remote(self.entry(), a_document())
        ids = {p["id"] for p in store.list_presets()}
        assert "builtin:announcement" in ids

    def test_a_remote_preset_never_shadows_a_user_preset(self):
        store.save_preset("Newsletter", a_document("Mine"))
        store.install_remote(self.entry(), a_document("Theirs"))
        assert store.load_preset("user:newsletter")["subject"] == "Mine"
        assert store.load_preset("remote:newsletter")["subject"] == "Theirs"

    def test_a_remote_only_preset_appears_without_shadowing_anything(self):
        store.install_remote(self.entry(slug="black-friday",
                                        name="Black Friday"), a_document())
        entries = store.list_presets()
        assert "remote:black-friday" in {p["id"] for p in entries}
        assert len([p for p in entries if p["source"] == "builtin"]) == 19

    def test_installing_records_the_revision(self):
        store.install_remote(self.entry(revision=7), a_document())
        entry = next(p for p in store.list_presets()
                     if p["id"] == "remote:newsletter")
        assert entry["revision"] == 7

    def test_revision_is_metadata_not_part_of_the_document(self):
        store.install_remote(self.entry(revision=7), a_document())
        doc = store.load_preset("remote:newsletter")
        assert "revision" not in doc
        assert doc["version"] == 1  # the document schema version, untouched

    def test_installed_revisions_reports_builtins_and_remotes_only(self):
        store.save_preset("Mine Only", a_document())
        store.install_remote(self.entry(revision=4), a_document())
        revisions = store.installed_revisions()
        assert revisions["newsletter"] == 4        # remote wins
        assert revisions["announcement"] == 1      # builtin default
        assert "mine-only" not in revisions        # user presets excluded

    def test_a_remote_preset_can_be_deleted(self):
        store.install_remote(self.entry(), a_document())
        store.delete_preset("remote:newsletter")
        ids = {p["id"] for p in store.list_presets()}
        assert "remote:newsletter" not in ids
        # removing the download reveals the bundled one again
        assert "builtin:newsletter" in ids

    @pytest.mark.parametrize("bad", ["../escape", "a/b", "UPPER", ""])
    def test_installing_refuses_a_traversing_slug(self, bad):
        with pytest.raises(store.PresetError):
            store.install_remote(self.entry(slug=bad), a_document())
