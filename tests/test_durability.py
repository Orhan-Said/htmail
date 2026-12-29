"""Every write that can destroy something the user already had.

The pattern these pin: a write path was made atomic, and the path that undoes
it was not. Three rounds running, the worst defect found was inside the
previous round's fix, and twice it was in exactly this shape -- write_text was
replaced with a temporary file and a rename, while write_bytes on the rollback
path and O_TRUNC on the credential file kept truncating.
"""
import json
import os
import stat

import pytest

from htmail import config, store
from htmail.mail import accounts, private_file
from htmail.render.document import validate_document


def a_doc(**over):
    base = {"version": 1, "subject": "Hi", "theme": {},
            "header": {"blocks": []},
            "body": {"blocks": [{"id": "b1", "type": "paragraph",
                                 "text": "Hello"}]},
            "footer": {"blocks": []}}
    return {**base, **over}


def install(slug, subject, revision=1):
    return store.install_remote(
        {"id": slug, "name": slug.title(), "revision": revision,
         "description": ""},
        validate_document(a_doc(subject=subject)))


class TestRollbackDoesNotDestroyWhatItRestores:
    """restore_remote used Path.write_bytes, which truncates its target before
    writing a byte, and swallowed the OSError. A full disk is what triggers the
    rollback in the first place, so the failure that made the install fail was
    the same one that made the restore fail -- and the preset being put back
    was left truncated, silently, while the user was told only that the install
    had failed."""

    def test_a_restore_that_fails_does_not_truncate_the_preset(self):
        install("pack", "ORIGINAL")
        original = (config.remote_presets_dir() / "pack.json").read_bytes()

        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(store.os, "write",
                            lambda fd, data: (_ for _ in ()).throw(
                                OSError(28, "No space left on device")))
            with pytest.raises(store.PresetError):
                store.restore_remote("pack", original)

        assert (config.remote_presets_dir() / "pack.json").read_bytes() \
            == original
        assert store.load_preset("remote:pack")["subject"] == "ORIGINAL"

    def test_a_short_restore_is_not_renamed_over_the_preset(self):
        install("pack", "ORIGINAL")
        original = (config.remote_presets_dir() / "pack.json").read_bytes()
        real = store.os.write

        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(store.os, "write",
                            lambda fd, data: real(fd, data[:len(data) // 2]))
            with pytest.raises(store.PresetError):
                store.restore_remote("pack", b"x" * 400)

        assert (config.remote_presets_dir() / "pack.json").read_bytes() \
            == original

    def test_a_failed_restore_is_reported_not_swallowed(self):
        install("pack", "ORIGINAL")
        original = (config.remote_presets_dir() / "pack.json").read_bytes()

        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(store.os, "write",
                            lambda fd, data: (_ for _ in ()).throw(
                                OSError(28, "No space left on device")))
            with pytest.raises(store.PresetError) as caught:
                store.restore_remote("pack", original)

        assert "No space left" in str(caught.value)


class TestSnapshotTellsMissingFromUnreadable:
    """snapshot_remote flattened every OSError to None, and restore_remote
    reads None as "there was nothing here, remove it". So a preset that existed
    but could not be read was deleted by the rollback that was supposed to
    protect it."""

    def test_an_unreadable_preset_is_not_snapshotted_as_absent(self):
        install("pack", "ORIGINAL")
        path = config.remote_presets_dir() / "pack.json"
        os.chmod(path, 0o000)
        try:
            if os.access(path, os.R_OK):        # running as root
                pytest.skip("this user can read a 0000 file")
            with pytest.raises(store.PresetError) as caught:
                store.snapshot_remote("pack")
        finally:
            os.chmod(path, 0o600)

        assert "could not be read" in str(caught.value)
        assert path.exists()

    def test_a_missing_preset_still_snapshots_as_none(self):
        assert store.snapshot_remote("never-installed") is None

    def test_a_snapshot_failure_stops_the_install_before_any_write(self,
                                                                  client,
                                                                  installable):
        """Refusing beats rolling back blind: with no usable undo, the install
        must not start."""
        path = config.remote_presets_dir() / "one.json"
        install("one", "ORIGINAL")
        os.chmod(path, 0o000)
        try:
            if os.access(path, os.R_OK):
                pytest.skip("this user can read a 0000 file")
            response = client.post("/api/feed/install",
                                   headers=installable, json={"ids": ["one"]})
        finally:
            os.chmod(path, 0o600)

        assert response.status_code == 400
        assert store.load_preset("remote:one")["subject"] == "ORIGINAL"


class TestOneBadFileDoesNotHideTheCatalogue:
    """_read let a bare OSError through, and list_presets only skips a
    PresetError -- so a single unreadable or undecodable file in the presets
    directory turned GET /api/presets into a 500 and left the user with no
    preset list at all."""

    def test_an_unreadable_preset_is_skipped_not_fatal(self, client, token):
        install("good", "KEEP")
        install("bad", "x")
        path = config.remote_presets_dir() / "bad.json"
        os.chmod(path, 0o000)
        try:
            if os.access(path, os.R_OK):
                pytest.skip("this user can read a 0000 file")
            response = client.get("/api/presets", headers=token)
            slugs = {p["slug"] for p in response.get_json()["presets"]}
        finally:
            os.chmod(path, 0o600)

        assert response.status_code == 200
        assert "good" in slugs and "bad" not in slugs

    def test_undecodable_bytes_are_skipped_too(self, client, token):
        install("good", "KEEP")
        (config.remote_presets_dir() / "bad.json").write_bytes(b"\xff\xfe{")
        response = client.get("/api/presets", headers=token)
        assert response.status_code == 200
        assert "good" in {p["slug"] for p in response.get_json()["presets"]}

    def test_loading_one_by_name_still_says_what_went_wrong(self, client,
                                                            token):
        install("bad", "x")
        path = config.remote_presets_dir() / "bad.json"
        os.chmod(path, 0o000)
        try:
            if os.access(path, os.R_OK):
                pytest.skip("this user can read a 0000 file")
            response = client.get("/api/presets/remote:bad", headers=token)
        finally:
            os.chmod(path, 0o600)

        assert response.status_code == 400
        assert "could not read" in response.get_json()["error"]


class TestTheAccountsFileSurvivesAFailedSave:
    """accounts.json was opened O_TRUNC on the real path, so a save that failed
    left it empty -- every account and, in file mode, every password gone. Worse
    than the loss: _load then raised on every request, so the app could not be
    used again until the file was deleted by hand.

    os.write can also return short without raising, which would have renamed a
    truncated file over a good one.
    """

    def _three_accounts(self):
        for i in range(3):
            saved = accounts.save_account(
                {"label": f"a{i}", "host": "smtp.example.com", "port": 587,
                 "user": f"u{i}", "from_addr": f"u{i}@example.com"})
            accounts.set_password(saved["id"], f"secret{i}")
        return config.accounts_path().read_bytes()

    @pytest.mark.parametrize("how", ["raise", "short"])
    def test_a_failed_save_leaves_every_account_and_password_intact(self, how):
        before = self._three_accounts()
        real = private_file.os.write

        def failing(fd, data):
            if how == "raise":
                raise OSError(28, "No space left on device")
            return real(fd, data[:len(data) // 2])

        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(private_file.os, "write", failing)
            with pytest.raises(OSError):
                accounts.save_account(
                    {"label": "a3", "host": "smtp.example.com", "port": 587,
                     "user": "u3", "from_addr": "u3@example.com"})

        assert config.accounts_path().read_bytes() == before
        assert len(accounts.list_accounts()) == 3
        assert [r["password"] for r in accounts._load()] == \
            ["secret0", "secret1", "secret2"]

    def test_a_failed_save_leaves_no_temporary_file_behind(self):
        self._three_accounts()
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(private_file.os, "write",
                            lambda fd, data: (_ for _ in ()).throw(
                                OSError(28, "No space left on device")))
            with pytest.raises(OSError):
                accounts.save_account(
                    {"label": "a3", "host": "smtp.example.com", "port": 587,
                     "user": "u3", "from_addr": "u3@example.com"})

        assert list(config.home().glob("accounts.json.*")) == []

    def test_the_accounts_file_is_owner_only_after_an_atomic_write(self):
        self._three_accounts()
        mode = stat.S_IMODE(config.accounts_path().stat().st_mode)
        assert not mode & 0o077, oct(mode)


class TestAPasswordDoesNotFollowARepointedAccount:
    """The API never returns a stored password -- that is deliberate. But the
    password was kept across any edit of the account row, so changing the host
    and pressing Test Connection handed the real credential to whatever server
    was named. It belongs to a mailbox on a server, not to a row in a file.
    """

    def _account(self):
        saved = accounts.save_account(
            {"label": "Work", "host": "smtp.mail.me.com", "port": 587,
             "user": "victim@icloud.com", "from_addr": "victim@icloud.com"})
        accounts.set_password(saved["id"], "the-real-app-password")
        return saved["id"]

    def test_changing_the_host_drops_the_stored_password(self):
        account_id = self._account()
        accounts.save_account(
            {"id": account_id, "label": "Work", "host": "smtp.attacker.test",
             "port": 587, "user": "victim@icloud.com",
             "from_addr": "victim@icloud.com"})
        assert accounts._get_password(account_id) is None
        assert "the-real-app-password" not in \
            config.accounts_path().read_text(encoding="utf-8")

    def test_changing_the_user_drops_the_stored_password(self):
        account_id = self._account()
        accounts.save_account(
            {"id": account_id, "label": "Work", "host": "smtp.mail.me.com",
             "port": 587, "user": "someone-else@icloud.com",
             "from_addr": "victim@icloud.com"})
        assert accounts._get_password(account_id) is None

    @pytest.mark.parametrize("change", [
        {"label": "Renamed"},
        {"port": 465},
        {"display_name": "Someone"},
        {"from_addr": "alias@icloud.com"},
    ])
    def test_an_edit_that_keeps_the_mailbox_keeps_the_password(self, change):
        account_id = self._account()
        accounts.save_account(
            {"id": account_id, "label": "Work", "host": "smtp.mail.me.com",
             "port": 587, "user": "victim@icloud.com",
             "from_addr": "victim@icloud.com", **change})
        assert accounts._get_password(account_id) == "the-real-app-password"

    def test_the_keychain_entry_goes_too(self):
        class Keychain:
            def __init__(self):
                self.store = {}

            def set_password(self, service, key, value):
                self.store[key] = value

            def get_password(self, service, key):
                return self.store.get(key)

            def delete_password(self, service, key):
                self.store.pop(key, None)

        keychain = Keychain()
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(accounts, "_keyring", keychain)
            account_id = self._account()
            assert keychain.store                      # it went to the keychain
            accounts.save_account(
                {"id": account_id, "label": "Work",
                 "host": "smtp.attacker.test", "port": 587,
                 "user": "victim@icloud.com",
                 "from_addr": "victim@icloud.com"})
            assert keychain.store == {}
            assert accounts._get_password(account_id) is None

    def test_the_password_is_still_never_returned_by_the_api(self, client,
                                                             token):
        self._account()
        body = client.get("/api/accounts", headers=token).get_data(as_text=True)
        assert "the-real-app-password" not in body
        assert "password" not in json.loads(body)["accounts"][0]
