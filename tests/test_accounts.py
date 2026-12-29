import json
import stat

import pytest

from htmail import config
from htmail.mail import accounts
from tests.test_keychain_entries import _as_legacy


@pytest.fixture
def no_keyring(monkeypatch):
    monkeypatch.setattr(accounts, "_keyring", None)


@pytest.fixture
def fake_keyring(monkeypatch):
    class FakeKeyring:
        def __init__(self):
            self.store = {}

        def set_password(self, service, name, password):
            self.store[(service, name)] = password

        def get_password(self, service, name):
            return self.store.get((service, name))

        def delete_password(self, service, name):
            self.store.pop((service, name), None)

    fake = FakeKeyring()
    monkeypatch.setattr(accounts, "_keyring", fake)
    return fake


def an_account(**over):
    return {"label": "iCloud", "host": "smtp.mail.me.com", "port": 587,
            "user": "me@icloud.com", "from_addr": "me@example.com",
            "display_name": "Me", "use_starttls": True, **over}


class TestValidation:
    def test_saving_returns_an_id(self):
        saved = accounts.save_account(an_account())
        assert saved["id"]

    @pytest.mark.parametrize("field", ["host", "user", "from_addr"])
    def test_required_fields(self, field):
        with pytest.raises(accounts.AccountError, match=field):
            accounts.save_account(an_account(**{field: ""}))

    @pytest.mark.parametrize("port", [0, 70000, "587", None])
    def test_port_must_be_a_sensible_integer(self, port):
        with pytest.raises(accounts.AccountError, match="port"):
            accounts.save_account(an_account(port=port))

    def test_from_addr_must_look_like_an_address(self):
        with pytest.raises(accounts.AccountError, match="from_addr"):
            accounts.save_account(an_account(from_addr="not-an-address"))

    def test_password_is_not_a_stored_field(self, no_keyring):
        accounts.save_account({**an_account(), "password": "hunter2"})
        raw = json.loads(config.accounts_path().read_text())
        assert "password" not in raw[0]


class TestCrud:
    def test_save_then_list(self):
        accounts.save_account(an_account())
        assert len(accounts.list_accounts()) == 1

    def test_save_with_existing_id_updates_in_place(self):
        saved = accounts.save_account(an_account())
        accounts.save_account({**an_account(label="Renamed"),
                               "id": saved["id"]})
        listed = accounts.list_accounts()
        assert len(listed) == 1
        assert listed[0]["label"] == "Renamed"

    def test_delete(self):
        saved = accounts.save_account(an_account())
        accounts.delete_account(saved["id"])
        assert accounts.list_accounts() == []

    def test_deleting_an_unknown_account_raises(self):
        with pytest.raises(accounts.AccountError, match="not found"):
            accounts.delete_account("nope")

    def test_listing_never_exposes_a_password(self, fake_keyring):
        saved = accounts.save_account(an_account())
        accounts.set_password(saved["id"], "hunter2")
        assert "hunter2" not in json.dumps(accounts.list_accounts())


class TestKeyringMode:
    def test_password_round_trips_through_the_keyring(self, fake_keyring):
        saved = accounts.save_account(an_account())
        accounts.set_password(saved["id"], "hunter2")
        assert accounts._get_password(saved["id"]) == "hunter2"
        assert accounts.storage_mode() == "keyring"

    def test_password_never_reaches_the_file(self, fake_keyring):
        saved = accounts.save_account(an_account())
        accounts.set_password(saved["id"], "hunter2")
        assert "hunter2" not in config.accounts_path().read_text()

    def test_deleting_an_account_drops_its_keyring_entry(self, fake_keyring):
        saved = accounts.save_account(an_account())
        accounts.set_password(saved["id"], "hunter2")
        accounts.delete_account(saved["id"])
        assert accounts._get_password(saved["id"]) is None


class TestFileMode:
    def test_password_round_trips_through_the_file(self, no_keyring):
        saved = accounts.save_account(an_account())
        accounts.set_password(saved["id"], "hunter2")
        assert accounts._get_password(saved["id"]) == "hunter2"
        assert accounts.storage_mode() == "file"

    def test_accounts_file_is_owner_only(self, no_keyring):
        saved = accounts.save_account(an_account())
        accounts.set_password(saved["id"], "hunter2")
        mode = stat.S_IMODE(config.accounts_path().stat().st_mode)
        assert mode == 0o600


class TestProviders:
    def test_known_providers_carry_host_and_port(self):
        for name, spec in accounts.PROVIDERS.items():
            assert spec["host"] or name == "custom"
            assert isinstance(spec["port"], int)

    def test_icloud_matches_the_original_script(self):
        assert accounts.PROVIDERS["icloud"]["host"] == "smtp.mail.me.com"
        assert accounts.PROVIDERS["icloud"]["port"] == 587

    def test_zoho_personal_and_free_accounts_use_smtp_zoho_com(self):
        # zoho.com/mail/help/zoho-smtp.html: personal (@zohomail.com) and
        # free organization accounts.
        assert accounts.PROVIDERS["zoho"] == {
            "label": "Zoho", "host": "smtp.zoho.com", "port": 587,
            "security": "starttls"}

    def test_zoho_paid_custom_domain_accounts_use_smtppro(self):
        # Same page: paid organization accounts (you@yourdomain.com).
        assert accounts.PROVIDERS["zoho-domain"] == {
            "label": "Zoho (custom domain)", "host": "smtppro.zoho.com",
            "port": 587, "security": "starttls"}


class SetRefused:
    """A keychain that can be read but refuses writes -- locked, or denied
    by the user at the macOS prompt. It may already hold an old password."""

    def __init__(self, store=None):
        self.store = dict(store or {})
        self.refuse = True

    def set_password(self, service, name, password):
        if self.refuse:
            raise RuntimeError("keychain locked")
        self.store[(service, name)] = password

    def get_password(self, service, name):
        return self.store.get((service, name))

    def delete_password(self, service, name):
        if self.refuse:
            raise RuntimeError("keychain locked")
        self.store.pop((service, name), None)


class TestKeychainRefusesAWrite:
    """Saving an account under a locked keychain raised straight out of
    set_password: an HTML 500, the account record stored, its password
    stored nowhere, and the app still reporting keyring mode."""

    def test_the_password_falls_back_to_the_file(self, monkeypatch):
        monkeypatch.setattr(accounts, "_keyring", SetRefused())
        saved = accounts.save_account(an_account())
        assert accounts.set_password(saved["id"], "hunter2") == "file"
        assert accounts._get_password(saved["id"]) == "hunter2"
        assert accounts.storage_mode() == "file"

    def test_a_stale_keychain_entry_does_not_win(self, monkeypatch):
        saved = accounts.save_account(an_account())
        _as_legacy(saved["id"])
        keychain = SetRefused({(accounts.SERVICE, saved["id"]): "old"})
        monkeypatch.setattr(accounts, "_keyring", keychain)
        accounts.set_password(saved["id"], "new")
        assert accounts._get_password(saved["id"]) == "new"

    def test_it_moves_to_the_keychain_once_unlocked(self, monkeypatch):
        saved = accounts.save_account(an_account())
        _as_legacy(saved["id"])
        keychain = SetRefused({(accounts.SERVICE, saved["id"]): "old"})
        monkeypatch.setattr(accounts, "_keyring", keychain)
        accounts.set_password(saved["id"], "new")
        keychain.refuse = False
        assert accounts._get_password(saved["id"]) == "new"
        assert list(keychain.store.values()) == ["new"]   # old one deleted
        assert "new" not in config.accounts_path().read_text()
        assert accounts.storage_mode() == "keyring"

    def test_a_working_keychain_reports_keyring(self, fake_keyring):
        saved = accounts.save_account(an_account())
        assert accounts.set_password(saved["id"], "hunter2") == "keyring"


class TestOneSaveDoesNotStripAnother:
    def test_another_accounts_file_password_survives(self, monkeypatch):
        """A keychain write for one account used to strip every password
        from the file, including ones that had never reached the keychain."""
        monkeypatch.setattr(accounts, "_keyring", SetRefused())
        first = accounts.save_account(an_account(user="a@icloud.com"))
        accounts.set_password(first["id"], "first-secret")
        second = accounts.save_account(an_account(user="b@icloud.com"))

        class OnlySecond(SetRefused):
            def set_password(self, service, name, password):
                if name != second["id"]:
                    raise RuntimeError("locked for this one")
                self.store[(service, name)] = password

        monkeypatch.setattr(accounts, "_keyring", OnlySecond())
        accounts.set_password(second["id"], "second-secret")
        assert accounts._get_password(first["id"]) == "first-secret"
        assert accounts._get_password(second["id"]) == "second-secret"


class TestConnectionSecurity:
    """Custom accounts could only use STARTTLS: use_starttls was hardcoded
    true in the form, so a port-465 server could not be reached at all."""

    def test_starttls_is_the_default(self, no_keyring):
        assert accounts.save_account(an_account())["security"] == "starttls"

    def test_implicit_tls_is_stored(self, no_keyring):
        saved = accounts.save_account(an_account(security="tls", port=465))
        assert saved["security"] == "tls"

    def test_an_unknown_mode_is_refused(self, no_keyring):
        with pytest.raises(accounts.AccountError, match="security"):
            accounts.save_account(an_account(security="ssl3"))

    def test_no_encryption_is_refused_for_a_remote_server(self, no_keyring):
        with pytest.raises(accounts.AccountError, match="localhost"):
            accounts.save_account(an_account(security="none"))

    def test_the_legacy_opt_out_counts_as_no_encryption(self, no_keyring):
        with pytest.raises(accounts.AccountError, match="localhost"):
            accounts.save_account(an_account(use_starttls=False))

    @pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "::1"])
    def test_no_encryption_is_allowed_to_this_machine(self, no_keyring, host):
        saved = accounts.save_account(an_account(security="none", host=host,
                                                 port=1025))
        assert saved["security"] == "none"

    def test_a_record_from_before_the_field_still_reads(self):
        assert accounts.security_of({"use_starttls": True}) == "starttls"
        assert accounts.security_of({"use_starttls": False}) == "none"
        assert accounts.security_of({}) == "starttls"

    def test_every_provider_names_its_mode(self):
        for spec in accounts.PROVIDERS.values():
            assert spec["security"] in accounts.SECURITY_MODES


class TestRepointingUnderALockedKeychain:
    """Pointing an account at a new server forgets its password, so the old
    server's password is never handed to the new one. Under a locked
    keychain the delete failed silently, the old entry stayed, and the next
    send or Test connection read it back and sent it to the new host."""

    def _saved_with_keychain_password(self, monkeypatch):
        saved = accounts.save_account(an_account())
        _as_legacy(saved["id"])
        keychain = SetRefused({(accounts.SERVICE, saved["id"]): "old-secret"})
        monkeypatch.setattr(accounts, "_keyring", keychain)
        return saved, keychain

    def test_the_old_password_is_not_used_for_the_new_server(
            self, monkeypatch):
        saved, _ = self._saved_with_keychain_password(monkeypatch)
        accounts.save_account({**an_account(host="smtp.evil.test"),
                               "id": saved["id"]})
        assert accounts._get_password(saved["id"]) is None

    def test_reading_a_stale_account_deletes_nothing(self, monkeypatch):
        """The entry may by now be a new password whose mark could not be
        cleared, so a read never deletes it. The mark alone blocks it."""
        saved, keychain = self._saved_with_keychain_password(monkeypatch)
        accounts.save_account({**an_account(host="smtp.other.test"),
                               "id": saved["id"]})
        keychain.refuse = False
        assert accounts._get_password(saved["id"]) is None
        assert (accounts.SERVICE, saved["id"]) in keychain.store

    def test_a_delete_that_reports_success_does_not_clear_the_mark(
            self, monkeypatch):
        """A delete that returns normally proves nothing: keyring's null
        backend does that and keeps nothing. Only a new password ends it."""
        saved, keychain = self._saved_with_keychain_password(monkeypatch)
        accounts.save_account({**an_account(host="smtp.other.test"),
                               "id": saved["id"]})
        keychain.refuse = False
        accounts._get_password(saved["id"])
        assert "keychain_stale" in config.accounts_path().read_text()

    def test_a_new_password_for_the_new_server_is_used(self, monkeypatch):
        saved, _ = self._saved_with_keychain_password(monkeypatch)
        accounts.save_account({**an_account(host="smtp.other.test"),
                               "id": saved["id"]})
        accounts.set_password(saved["id"], "new-secret")
        assert accounts._get_password(saved["id"]) == "new-secret"

    def test_a_keychain_write_clears_the_mark(self, monkeypatch):
        saved, keychain = self._saved_with_keychain_password(monkeypatch)
        accounts.save_account({**an_account(host="smtp.other.test"),
                               "id": saved["id"]})
        keychain.refuse = False
        accounts.set_password(saved["id"], "new-secret")
        assert accounts._get_password(saved["id"]) == "new-secret"
        assert "keychain_stale" not in config.accounts_path().read_text()

    def test_renaming_keeps_the_mark(self, monkeypatch):
        saved, _ = self._saved_with_keychain_password(monkeypatch)
        moved = {**an_account(host="smtp.other.test"), "id": saved["id"]}
        accounts.save_account(moved)
        accounts.save_account({**moved, "label": "Renamed"})
        assert accounts._get_password(saved["id"]) is None

    def test_the_mark_is_never_exposed(self, monkeypatch):
        saved, _ = self._saved_with_keychain_password(monkeypatch)
        result = accounts.save_account({**an_account(host="smtp.other.test"),
                                        "id": saved["id"]})
        assert "keychain_stale" not in result
        assert "keychain_stale" not in accounts.get_account(saved["id"])
        assert all("keychain_stale" not in a
                   for a in accounts.list_accounts())

    def test_migrating_a_file_password_clears_the_mark(self, monkeypatch):
        """Migration overwrites the stale entry. Keeping the mark afterwards
        would hide the password it just moved."""
        saved, keychain = self._saved_with_keychain_password(monkeypatch)
        accounts.save_account({**an_account(host="smtp.other.test"),
                               "id": saved["id"]})
        accounts.set_password(saved["id"], "new-secret")   # refused: file
        keychain.refuse = False
        assert accounts._get_password(saved["id"]) == "new-secret"  # migrates
        assert list(keychain.store.values()) == ["new-secret"]
        assert accounts._get_password(saved["id"]) == "new-secret"  # keychain
        assert "keychain_stale" not in config.accounts_path().read_text()

    def test_repointing_without_keyring_installed_still_marks(
            self, monkeypatch):
        """No keyring module means the entry cannot be checked, not that it
        is gone. Treating it as gone failed open once keyring came back."""
        saved, keychain = self._saved_with_keychain_password(monkeypatch)
        monkeypatch.setattr(accounts, "_keyring", None)
        accounts.save_account({**an_account(host="smtp.evil.test"),
                               "id": saved["id"]})
        monkeypatch.setattr(accounts, "_keyring", keychain)
        assert accounts._get_password(saved["id"]) is None


class TestAddressGrammar:
    @pytest.mark.parametrize("bad", ["user@foo>bar.com", "a<b@x.com",
                                     "me@ex(ample).com", "a@b.com,c@d.com",
                                     'me@"x".com', "me@[1.2.3.4]"])
    def test_an_address_a_mail_parser_would_misread_is_refused(self, bad):
        with pytest.raises(accounts.AccountError, match="from_addr"):
            accounts.save_account(an_account(from_addr=bad))

    @pytest.mark.parametrize("good", ["me@exämple.com",
                                      "first.last+tag@sub.example.co.uk",
                                      '"foo,bar"@example.com'])
    def test_ordinary_and_internationalised_addresses_are_kept(self, good):
        assert accounts.save_account(an_account(from_addr=good))[
            "from_addr"] == good

    @pytest.mark.parametrize("bad", ["me@a..com", "me@example.com.",
                                     "me@.example.com", "a\x00b@example.com",
                                     "a\x7fb@example.com", "me@example"])
    def test_an_address_that_cannot_be_sent_from_is_refused(self, bad):
        """Each of these saved, then crashed or misaddressed every send."""
        with pytest.raises(accounts.AccountError, match="from_addr"):
            accounts.save_account(an_account(from_addr=bad))

    def test_an_address_over_the_send_limit_is_refused(self):
        with pytest.raises(accounts.AccountError, match="limit"):
            accounts.save_account(an_account(
                from_addr="a" * 5_000 + "@example.com"))

    @pytest.mark.parametrize("name", ["Me\x07", "A\u0085B"])
    def test_a_control_character_in_the_name_is_refused(self, name):
        with pytest.raises(accounts.AccountError, match="control character"):
            accounts.save_account(an_account(display_name=name))

    def test_an_address_whose_message_id_cannot_be_made_is_refused(self):
        with pytest.raises(accounts.AccountError, match="message id"):
            accounts.save_account(an_account(from_addr="me@l\u00a8ou.com"))

    def test_a_non_ascii_local_part_needs_no_display_name(self):
        """The stdlib cannot put that pair in a header, so the form says so
        at save time instead of every send failing."""
        with pytest.raises(accounts.AccountError, match="display name"):
            accounts.save_account(an_account(from_addr="jos\u00e9@example.com"))
        saved = accounts.save_account(an_account(
            from_addr="jos\u00e9@example.com", display_name=""))
        assert saved["from_addr"] == "jos\u00e9@example.com"


class TestBracketedLoopback:
    def test_a_bracketed_ipv6_loopback_is_stored_without_brackets(self):
        """smtplib cannot connect to "[::1]", so accepting it as written
        saved an account that could never send."""
        saved = accounts.save_account(an_account(host="[::1]", port=1025,
                                                 security="none"))
        assert saved["host"] == "::1"


class FailingWrites:
    """Fail the nth and later writes of accounts.json, as a full disk would."""

    def __init__(self, monkeypatch, fail_from):
        self.calls = 0
        self.real = accounts._write
        self.fail_from = fail_from
        monkeypatch.setattr(accounts, "_write", self)

    def __call__(self, records):
        self.calls += 1
        if self.calls >= self.fail_from:
            raise OSError(28, "No space left on device")
        self.real(records)


class TestAWriteFailsAroundTheKeychain:
    """A file password wins over the keychain. When the keychain took the
    new password but the file write that removes the old copy failed, the
    old one won, and migration then pushed it back over the new one."""

    def _file_password(self, monkeypatch, old="old-secret"):
        saved = accounts.save_account(an_account())
        keychain = SetRefused()
        monkeypatch.setattr(accounts, "_keyring", keychain)
        accounts.set_password(saved["id"], old)             # refused: file
        keychain.refuse = False
        return saved["id"], keychain

    def test_the_new_password_replaces_the_file_copy_in_one_write(
            self, monkeypatch):
        # The record names the new keychain entry and loses its file copy
        # in the same write, so no failure can leave the old one winning.
        account_id, keychain = self._file_password(monkeypatch)
        writes = FailingWrites(monkeypatch, fail_from=2)
        assert accounts.set_password(account_id, "new-secret") == "keyring"
        assert writes.calls == 1
        assert accounts._get_password(account_id) == "new-secret"
        assert "old-secret" not in config.accounts_path().read_text()
        assert list(keychain.store.values()) == ["new-secret"]

    def test_nothing_changes_when_the_first_write_fails(self, monkeypatch):
        account_id, keychain = self._file_password(monkeypatch)
        FailingWrites(monkeypatch, fail_from=1)
        with pytest.raises(OSError):
            accounts.set_password(account_id, "new-secret")
        assert accounts._get_password(account_id) == "old-secret"
        assert "new-secret" not in keychain.store.values()

    def test_a_stale_mark_that_cannot_be_cleared_fails_closed(
            self, monkeypatch):
        """The keychain took the new password but the write that drops the
        mark failed: nothing is read back, least of all the old password."""
        saved = accounts.save_account(an_account())
        _as_legacy(saved["id"])
        keychain = SetRefused({(accounts.SERVICE, saved["id"]): "old"})
        monkeypatch.setattr(accounts, "_keyring", keychain)
        accounts.save_account({**an_account(host="smtp.other.test"),
                               "id": saved["id"]})          # marked stale
        keychain.refuse = False
        FailingWrites(monkeypatch, fail_from=1)
        with pytest.raises(OSError):
            accounts.set_password(saved["id"], "new-secret")
        assert accounts._get_password(saved["id"]) is None
        # The entry the failed store wrote is removed: no record names it.
        assert "new-secret" not in keychain.store.values()

    def test_a_stale_only_record_never_puts_plaintext_in_the_file(
            self, monkeypatch):
        """Writing the file first is only needed to outrank an old file
        password. With nothing but a mark, it put a keychain user's new
        password on disk for the length of the keychain prompt."""
        saved = accounts.save_account(an_account())
        _as_legacy(saved["id"])
        keychain = SetRefused({(accounts.SERVICE, saved["id"]): "old"})
        monkeypatch.setattr(accounts, "_keyring", keychain)
        accounts.save_account({**an_account(host="smtp.other.test"),
                               "id": saved["id"]})          # marked stale
        keychain.refuse = False
        written = []
        real = accounts._write
        monkeypatch.setattr(accounts, "_write",
                            lambda records: written.append(records)
                            or real(records))
        assert accounts.set_password(saved["id"], "new-secret") == "keyring"
        assert all("password" not in r for rs in written for r in rs)
        assert accounts._get_password(saved["id"]) == "new-secret"

    def test_an_account_with_no_file_copy_never_has_its_password_there(
            self, fake_keyring, monkeypatch):
        saved = accounts.save_account(an_account())
        written = []
        real = accounts._write
        monkeypatch.setattr(accounts, "_write",
                            lambda records: written.append(records)
                            or real(records))
        assert accounts.set_password(saved["id"], "pw") == "keyring"
        assert written                      # the record names its entry
        assert all("password" not in r for rs in written for r in rs)


class TestMigrationWriteFails:
    def test_reading_a_password_survives_a_full_disk(self, monkeypatch):
        saved = accounts.save_account(an_account())
        keychain = SetRefused()
        monkeypatch.setattr(accounts, "_keyring", keychain)
        accounts.set_password(saved["id"], "secret")        # refused: file
        keychain.refuse = False
        FailingWrites(monkeypatch, fail_from=1)
        assert accounts._get_password(saved["id"]) == "secret"
        assert accounts.migrate_plaintext() == 0

    def test_reading_a_stale_account_survives_a_full_disk(self, monkeypatch):
        saved = accounts.save_account(an_account())
        _as_legacy(saved["id"])
        keychain = SetRefused({(accounts.SERVICE, saved["id"]): "old"})
        monkeypatch.setattr(accounts, "_keyring", keychain)
        accounts.save_account({**an_account(host="smtp.other.test"),
                               "id": saved["id"]})          # marked stale
        keychain.refuse = False
        FailingWrites(monkeypatch, fail_from=1)
        assert accounts._get_password(saved["id"]) is None


class NullKeychain:
    """keyring's null backend: every call returns normally and nothing is
    kept. Chosen with `keyring --disable` or PYTHON_KEYRING_BACKEND."""

    def set_password(self, service, name, password):
        pass

    def get_password(self, service, name):
        return None

    def delete_password(self, service, name):
        pass


class TestANullKeychain:
    """A backend that accepts every call and stores nothing looked like a
    successful delete, so re-pointing left no mark, and a real keychain
    coming back later handed the old server's password to the new one."""

    def _saved_with_keychain_password(self, fake_keyring):
        saved = accounts.save_account(an_account())
        _as_legacy(saved["id"])
        fake_keyring.store[(accounts.SERVICE, saved["id"])] = "old-secret"
        return saved

    def test_repointing_under_it_still_protects_the_old_password(
            self, fake_keyring, monkeypatch):
        saved = self._saved_with_keychain_password(fake_keyring)
        monkeypatch.setattr(accounts, "_keyring", NullKeychain())
        accounts.save_account({**an_account(host="smtp.evil.test"),
                               "id": saved["id"]})
        monkeypatch.setattr(accounts, "_keyring", fake_keyring)
        assert accounts._get_password(saved["id"]) is None

    def test_a_password_set_under_it_is_kept_in_the_file(self, monkeypatch):
        monkeypatch.setattr(accounts, "_keyring", NullKeychain())
        saved = accounts.save_account(an_account())
        assert accounts.set_password(saved["id"], "pw") == "file"
        assert accounts._get_password(saved["id"]) == "pw"

    def test_the_old_password_stays_hidden_after_a_new_one_under_it(
            self, fake_keyring, monkeypatch):
        saved = self._saved_with_keychain_password(fake_keyring)
        monkeypatch.setattr(accounts, "_keyring", NullKeychain())
        accounts.save_account({**an_account(host="smtp.evil.test"),
                               "id": saved["id"]})
        accounts.set_password(saved["id"], "new-secret")
        monkeypatch.setattr(accounts, "_keyring", fake_keyring)
        assert accounts._get_password(saved["id"]) == "new-secret"
        assert list(fake_keyring.store.values()) == ["new-secret"]

    def test_migration_does_not_drop_a_file_password_into_it(
            self, no_keyring, monkeypatch):
        saved = accounts.save_account(an_account())
        accounts.set_password(saved["id"], "pw")            # no keyring: file
        monkeypatch.setattr(accounts, "_keyring", NullKeychain())
        assert accounts.migrate_plaintext() == 0
        assert accounts._get_password(saved["id"]) == "pw"

    def test_repointing_under_a_working_keychain_marks_too(self, fake_keyring):
        saved = self._saved_with_keychain_password(fake_keyring)
        accounts.save_account({**an_account(host="smtp.other.test"),
                               "id": saved["id"]})
        assert "keychain_stale" in config.accounts_path().read_text()
        accounts.set_password(saved["id"], "new-secret")
        assert "keychain_stale" not in config.accounts_path().read_text()
        assert accounts._get_password(saved["id"]) == "new-secret"


class TestConcurrentSaves:
    """Flask serves requests on threads, and every change to accounts.json
    is a read, a change and a write."""

    def test_two_new_accounts_saved_at_once_are_both_kept(self, monkeypatch):
        import threading
        import time
        real_load = accounts._load
        first = threading.Event()

        def slow_load():
            records = real_load()
            if not first.is_set():
                first.set()
                time.sleep(0.3)         # the other save reads meanwhile
            return records

        monkeypatch.setattr(accounts, "_load", slow_load)
        threads = [threading.Thread(target=accounts.save_account,
                                    args=(an_account(host=h),))
                   for h in ("smtp.one.test", "smtp.two.test")]
        threads[0].start()
        first.wait()
        threads[1].start()
        for t in threads:
            t.join()
        hosts = sorted(r["host"] for r in real_load())
        assert hosts == ["smtp.one.test", "smtp.two.test"]

    def test_a_re_point_cannot_slip_between_a_save_and_its_password(
            self, fake_keyring, monkeypatch):
        """A save of the old settings paused before storing its password;
        a re-point of the same account ran in between; the password then
        landed on the re-pointed account and went to the new host. The
        paused save is now refused whole: writing it after the re-point
        would undo a save that finished first."""
        import threading
        saved = accounts.save_account(an_account())
        real_store = accounts._keychain_store
        inside, release = threading.Event(), threading.Event()

        def paused_store(account_id, password):
            inside.set()
            release.wait(5)
            return real_store(account_id, password)

        monkeypatch.setattr(accounts, "_keychain_store", paused_store)
        refused = []

        def save_old_settings():
            try:
                accounts.save_with_password(
                    {**an_account(), "id": saved["id"]}, "old-secret")
            except accounts.AccountChanged as exc:
                refused.append(exc)

        old_settings = threading.Thread(target=save_old_settings)
        old_settings.start()
        inside.wait(5)
        # The keychain write runs with the lock released, so the re-point
        # goes through now.
        accounts.save_account(
            {**an_account(host="smtp.evil.test"), "id": saved["id"]})
        release.set()
        old_settings.join()
        assert refused
        account, password = accounts.get_credentials(saved["id"])
        assert (account["host"], password) == ("smtp.evil.test", None)
        assert "old-secret" not in fake_keyring.store.values()

    def test_save_with_password_reports_where_it_went(self, fake_keyring):
        saved, stored = accounts.save_with_password(an_account(), "pw")
        assert stored == "keyring"
        assert accounts._get_password(saved["id"]) == "pw"
        assert accounts.save_with_password(an_account(), None)[1] is None
