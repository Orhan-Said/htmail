"""Security-audit regressions: stored credentials -- file permissions,
keychain migration, and what happens when the keychain fails.

Each class names the finding it pins. These exist because the behaviour was
wrong once and the wrongness was not visible from the outside.
"""
import stat

from htmail import config
from htmail.mail import accounts


class TestCredentialStorage:
    def test_directories_are_private(self):
        config.user_presets_dir()
        config.remote_presets_dir()
        for path in (config.home(), config.home() / "presets",
                     config.home() / "remote"):
            mode = stat.S_IMODE(path.stat().st_mode)
            assert not mode & 0o077, f"{path} is {oct(mode)}"

    def test_accounts_file_is_private_from_creation(self, monkeypatch):
        monkeypatch.setattr(accounts, "_keyring", None)
        saved = accounts.save_account({
            "label": "l", "host": "h", "port": 587, "user": "u",
            "from_addr": "me@e.com", "display_name": "", "use_starttls": True})
        accounts.set_password(saved["id"], "hunter2")
        mode = stat.S_IMODE(config.accounts_path().stat().st_mode)
        assert mode == 0o600

    def test_installing_keyring_clears_the_plaintext_password(self,
                                                              monkeypatch):
        """Running in file mode and later installing keyring used to leave
        the old plaintext password in accounts.json for ever."""
        monkeypatch.setattr(accounts, "_keyring", None)
        saved = accounts.save_account({
            "label": "l", "host": "h", "port": 587, "user": "u",
            "from_addr": "me@e.com", "display_name": "", "use_starttls": True})
        accounts.set_password(saved["id"], "hunter2")
        assert "hunter2" in config.accounts_path().read_text()

        class FakeKeyring:
            def __init__(self):
                self.store = {}

            def set_password(self, service, name, password):
                self.store[(service, name)] = password

            def get_password(self, service, name):
                return self.store.get((service, name))

            def delete_password(self, service, name):
                self.store.pop((service, name), None)

        monkeypatch.setattr(accounts, "_keyring", FakeKeyring())
        accounts.set_password(saved["id"], "hunter2")
        assert "hunter2" not in config.accounts_path().read_text()
        assert accounts._get_password(saved["id"]) == "hunter2"


class TestPermissionMigration:
    """Files and directories left insecure by an older version must be
    corrected, not merely created correctly next time."""

    def test_a_pre_existing_world_readable_accounts_file_is_tightened(
            self, monkeypatch):
        monkeypatch.setattr(accounts, "_keyring", None)
        path = config.accounts_path()
        path.write_text("[]", encoding="utf-8")
        path.chmod(0o644)
        saved = accounts.save_account({
            "label": "l", "host": "h", "port": 587, "user": "u",
            "from_addr": "me@e.com", "display_name": "", "use_starttls": True})
        accounts.set_password(saved["id"], "hunter2")
        assert stat.S_IMODE(path.stat().st_mode) == 0o600

    def test_a_pre_existing_open_home_directory_is_tightened(self):
        home = config.home()
        home.mkdir(parents=True, exist_ok=True)
        home.chmod(0o755)
        config.user_presets_dir()
        assert not stat.S_IMODE(home.stat().st_mode) & 0o077


class TestKeyringMigrationOnRead:
    """Installing keyring after running in file mode left the plaintext
    behind until the user happened to re-save the account."""

    class FakeKeyring:
        def __init__(self):
            self.store = {}

        def set_password(self, service, name, password):
            self.store[(service, name)] = password

        def get_password(self, service, name):
            return self.store.get((service, name))

        def delete_password(self, service, name):
            self.store.pop((service, name), None)

    def test_a_plain_read_migrates_and_clears_the_plaintext(self,
                                                            monkeypatch):
        monkeypatch.setattr(accounts, "_keyring", None)
        saved = accounts.save_account({
            "label": "l", "host": "h", "port": 587, "user": "u",
            "from_addr": "me@e.com", "display_name": "", "use_starttls": True})
        accounts.set_password(saved["id"], "hunter2")
        assert "hunter2" in config.accounts_path().read_text()

        monkeypatch.setattr(accounts, "_keyring", self.FakeKeyring())
        assert accounts._get_password(saved["id"]) == "hunter2"
        assert "hunter2" not in config.accounts_path().read_text()

    def test_an_account_with_no_stored_password_returns_none(self,
                                                             monkeypatch):
        monkeypatch.setattr(accounts, "_keyring", self.FakeKeyring())
        saved = accounts.save_account({
            "label": "l", "host": "h", "port": 587, "user": "u",
            "from_addr": "me@e.com", "display_name": "", "use_starttls": True})
        assert accounts._get_password(saved["id"]) is None


class TestEagerKeyringMigration:
    """Reporting 'keyring' while plaintext sat in the file was the real
    problem: migration only happened if a password was later read."""

    class FakeKeyring:
        def __init__(self):
            self.store = {}

        def set_password(self, service, name, password):
            self.store[(service, name)] = password

        def get_password(self, service, name):
            return self.store.get((service, name))

        def delete_password(self, service, name):
            self.store.pop((service, name), None)

    def _two_file_mode_accounts(self, monkeypatch):
        monkeypatch.setattr(accounts, "_keyring", None)
        first = accounts.save_account({
            "label": "one", "host": "h", "port": 587, "user": "u",
            "from_addr": "a@e.com", "display_name": "", "use_starttls": True})
        second = accounts.save_account({
            "label": "two", "host": "h", "port": 587, "user": "u2",
            "from_addr": "b@e.com", "display_name": "", "use_starttls": True})
        accounts.set_password(first["id"], "SECRET1")
        accounts.set_password(second["id"], "SECRET2")
        return first, second

    def test_listing_accounts_migrates_every_password(self, monkeypatch):
        first, second = self._two_file_mode_accounts(monkeypatch)
        monkeypatch.setattr(accounts, "_keyring", self.FakeKeyring())

        accounts.list_accounts()          # a plain startup, no password read

        contents = config.accounts_path().read_text()
        assert "SECRET1" not in contents
        assert "SECRET2" not in contents
        assert accounts._get_password(first["id"]) == "SECRET1"
        assert accounts._get_password(second["id"]) == "SECRET2"

    def test_migration_reports_how_many_it_moved(self, monkeypatch):
        self._two_file_mode_accounts(monkeypatch)
        monkeypatch.setattr(accounts, "_keyring", self.FakeKeyring())
        assert accounts.migrate_plaintext() == 2
        assert accounts.migrate_plaintext() == 0    # idempotent

    def test_migration_does_nothing_without_keyring(self, monkeypatch):
        self._two_file_mode_accounts(monkeypatch)
        assert accounts.migrate_plaintext() == 0
        assert "SECRET1" in config.accounts_path().read_text()


class TestKeychainFailuresDegradeGracefully:
    """Migration is an opportunistic improvement on a read path. A locked
    keychain is ordinary on macOS, and it must not break the app."""

    class Locked:
        def set_password(self, *args):
            raise RuntimeError("keychain locked")

        def get_password(self, *args):
            raise RuntimeError("keychain locked")

        def delete_password(self, *args):
            pass

    class Working:
        def __init__(self):
            self.store = {}

        def set_password(self, service, name, password):
            self.store[(service, name)] = password

        def get_password(self, service, name):
            return self.store.get((service, name))

        def delete_password(self, service, name):
            self.store.pop((service, name), None)

    def _file_mode_account(self, monkeypatch):
        monkeypatch.setattr(accounts, "_keyring", None)
        saved = accounts.save_account({
            "label": "l", "host": "h", "port": 587, "user": "u",
            "from_addr": "a@e.com", "display_name": "", "use_starttls": True})
        accounts.set_password(saved["id"], "hunter2")
        return saved["id"]

    def test_listing_accounts_survives_a_locked_keychain(self, monkeypatch):
        """Opening the accounts screen must not 500."""
        self._file_mode_account(monkeypatch)
        monkeypatch.setattr(accounts, "_keyring", self.Locked())
        assert len(accounts.list_accounts()) == 1

    def test_a_locked_keychain_does_not_lose_the_password(self, monkeypatch):
        self._file_mode_account(monkeypatch)
        monkeypatch.setattr(accounts, "_keyring", self.Locked())
        accounts.list_accounts()
        assert "hunter2" in config.accounts_path().read_text()

    def test_sending_still_works_with_a_locked_keychain(self, monkeypatch):
        """Without a file fallback, installing keyring would report 'no
        password stored' while the password sat in accounts.json."""
        account_id = self._file_mode_account(monkeypatch)
        monkeypatch.setattr(accounts, "_keyring", self.Locked())
        assert accounts._get_password(account_id) == "hunter2"

    def test_sending_works_with_no_keyring_installed(self, monkeypatch):
        account_id = self._file_mode_account(monkeypatch)
        assert accounts._get_password(account_id) == "hunter2"

    def test_a_working_keychain_still_clears_the_plaintext(self,
                                                           monkeypatch):
        account_id = self._file_mode_account(monkeypatch)
        monkeypatch.setattr(accounts, "_keyring", self.Working())
        accounts.list_accounts()
        assert "hunter2" not in config.accounts_path().read_text()
        assert accounts._get_password(account_id) == "hunter2"

    def test_a_half_failed_migration_loses_nothing(self, monkeypatch):
        """If the keychain accepts one password then fails, the file must
        still hold every password."""
        monkeypatch.setattr(accounts, "_keyring", None)
        first = accounts.save_account({
            "label": "1", "host": "h", "port": 587, "user": "u",
            "from_addr": "a@e.com", "display_name": "", "use_starttls": True})
        second = accounts.save_account({
            "label": "2", "host": "h", "port": 587, "user": "u2",
            "from_addr": "b@e.com", "display_name": "", "use_starttls": True})
        accounts.set_password(first["id"], "SECRET1")
        accounts.set_password(second["id"], "SECRET2")

        class Flaky:
            def __init__(self):
                self.calls = 0

            def set_password(self, service, name, password):
                self.calls += 1
                if self.calls == 2:
                    raise RuntimeError("keychain locked")

            def get_password(self, service, name):
                return None

            def delete_password(self, service, name):
                pass

        monkeypatch.setattr(accounts, "_keyring", Flaky())
        assert accounts.migrate_plaintext() == 0
        contents = config.accounts_path().read_text()
        assert "SECRET1" in contents
        assert "SECRET2" in contents


class TestStorageModeIsHonest:
    """Reporting "keyring" merely because the package imports told the user
    their password was in the keychain while it sat in the file."""

    class Locked:
        def set_password(self, *args):
            raise RuntimeError("keychain locked")

        def get_password(self, *args):
            raise RuntimeError("keychain locked")

        def delete_password(self, *args):
            pass

    class Working:
        def __init__(self):
            self.store = {}

        def set_password(self, service, name, password):
            self.store[(service, name)] = password

        def get_password(self, service, name):
            return self.store.get((service, name))

        def delete_password(self, service, name):
            self.store.pop((service, name), None)

    def _file_mode_password(self, monkeypatch):
        monkeypatch.setattr(accounts, "_keyring", None)
        saved = accounts.save_account({
            "label": "l", "host": "h", "port": 587, "user": "u",
            "from_addr": "a@e.com", "display_name": "", "use_starttls": True})
        accounts.set_password(saved["id"], "hunter2")
        return saved

    def test_a_locked_keychain_reports_file(self, monkeypatch):
        self._file_mode_password(monkeypatch)
        monkeypatch.setattr(accounts, "_keyring", self.Locked())
        assert accounts.storage_mode() == "file"

    def test_a_working_keychain_reports_keyring_once_migrated(self,
                                                              monkeypatch):
        self._file_mode_password(monkeypatch)
        monkeypatch.setattr(accounts, "_keyring", self.Working())
        accounts.list_accounts()
        assert accounts.storage_mode() == "keyring"

    def test_no_keyring_reports_file(self, monkeypatch):
        self._file_mode_password(monkeypatch)
        assert accounts.storage_mode() == "file"
