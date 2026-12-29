"""What PyPI is told about the package.

The version lives once, in htmail/config.py. pyproject reads it from there,
so a release cannot ship a wheel that says one version while the app reports
another.
"""
import re
import subprocess
import tomllib

from tests.paths import REPO_ROOT

with open(REPO_ROOT / "pyproject.toml", "rb") as _handle:
    PYPROJECT = tomllib.load(_handle)


def test_the_version_is_read_from_config():
    project = PYPROJECT["project"]
    assert "version" not in project
    assert project["dynamic"] == ["version"]
    assert PYPROJECT["tool"]["setuptools"]["dynamic"]["version"] == {
        "attr": "htmail.config.VERSION"}


def test_the_build_floor_understands_the_license_string():
    """setuptools 68 refuses license = "MIT"; 77 is the first that reads it."""
    assert PYPROJECT["build-system"]["requires"] == ["setuptools>=77"]
    assert PYPROJECT["project"]["license"] == "MIT"


def test_every_directory_the_package_ships_is_a_declared_package():
    """setuptools still copies static/ and presets/ through package-data
    when they are left out of packages, but it warns that a later release
    may stop. Declaring every directory keeps the wheel from depending on
    that."""
    tracked = subprocess.run(["git", "ls-files", "htmail"], cwd=REPO_ROOT,
                             capture_output=True, text=True,
                             check=True).stdout.split()
    directories = {path.rsplit("/", 1)[0].replace("/", ".")
                   for path in tracked}
    assert directories == {"htmail", "htmail.mail", "htmail.mcp_server",
                           "htmail.presets", "htmail.render", "htmail.static"}
    assert sorted(PYPROJECT["tool"]["setuptools"]["packages"]) == sorted(
        directories)


def test_the_project_links_point_at_the_public_homes():
    assert PYPROJECT["project"]["urls"] == {
        "Homepage": "https://orhansaid.com/htmail",
        "Source": "https://github.com/Orhan-Said/htmail",
        "Issues": "https://github.com/Orhan-Said/htmail/issues",
        "Changelog":
            "https://github.com/Orhan-Said/htmail/blob/main/CHANGELOG.md",
    }


def test_every_readme_link_works_on_the_pypi_page():
    """PyPI shows README.md as the project page, with no repository around
    it, so a relative link or image there leads nowhere."""
    targets = re.findall(r"\]\(([^)\s]+)\)",
                         (REPO_ROOT / "README.md").read_text(encoding="utf-8"))
    assert targets
    relative = [t for t in targets if not t.startswith(("https://", "#"))]
    assert relative == []
