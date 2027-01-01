from htmail import config


def test_home_defaults_to_dot_htmail_in_user_home(monkeypatch, tmp_path):
    monkeypatch.delenv("HTMAIL_HOME", raising=False)
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    assert config.home() == tmp_path / ".htmail"


def test_home_honours_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("HTMAIL_HOME", str(tmp_path / "custom"))
    assert config.home() == tmp_path / "custom"


def test_user_presets_dir_is_created_on_demand(monkeypatch, tmp_path):
    monkeypatch.setenv("HTMAIL_HOME", str(tmp_path / "h"))
    d = config.user_presets_dir()
    assert d.is_dir()
    assert d == tmp_path / "h" / "presets"


def test_builtin_presets_dir_lives_in_the_repo(monkeypatch, tmp_path):
    monkeypatch.setenv("HTMAIL_HOME", str(tmp_path / "h"))
    assert config.presets_dir().name == "presets"
    assert (tmp_path / "h") not in config.presets_dir().parents


class TestTheBundledAssetsTravelWithTheCode:
    """They shipped as data-files, which land in share/htmail -- nowhere the
    code looks. A pip-installed build served a 500 for the front page and an
    empty preset catalogue; only an editable install ever worked. They are
    package data now, resolved next to config.py.
    """

    def test_the_presets_live_inside_the_package(self):
        assert config.presets_dir().parent == config.PACKAGE_ROOT
        assert config.presets_dir().is_dir()

    def test_all_nineteen_built_in_presets_are_present(self):
        assert len(list(config.presets_dir().glob("*.json"))) == 19

    def test_the_interface_lives_inside_the_package_too(self):
        static = config.PACKAGE_ROOT / "static"
        assert (static / "index.html").is_file()
        assert (static / "app.js").is_file()
        assert (static / "style.css").is_file()
        assert (static / "sheets.css").is_file()

    def test_setuptools_is_told_to_ship_them(self):
        """A path that resolves in a checkout says nothing about a wheel.
        This pins the declaration that puts them in one."""
        import tomllib

        from tests.paths import REPO_ROOT

        with open(REPO_ROOT / "pyproject.toml", "rb") as handle:
            pyproject = tomllib.load(handle)
        setuptools = pyproject["tool"]["setuptools"]
        assert setuptools["packages"] == ["htmail", "htmail.mail",
                                          "htmail.mcp_server",
                                          "htmail.presets", "htmail.render",
                                          "htmail.static"]
        assert set(setuptools["package-data"]["htmail"]) == {
            "static/*", "presets/*.json"}
        assert "data-files" not in setuptools
        assert pyproject["project"]["scripts"]["htmail"] == "htmail.app:main"
