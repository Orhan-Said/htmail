"""tools/metadata_check.py refuses a wheel or sdist PyPI would refuse, or
would show without its README, before release.yml hands it to an upload."""
import importlib.util
import io
import tarfile
import zipfile

import pytest

from tests.paths import REPO_ROOT

_spec = importlib.util.spec_from_file_location(
    "metadata_check", REPO_ROOT / "tools" / "metadata_check.py")
mc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mc)

GOOD = """\
Metadata-Version: 2.4
Name: htmail
Version: 0.1.0
License-Expression: MIT
Requires-Python: >=3.11
Description-Content-Type: text/markdown
Requires-Dist: flask>=3.0

# htmail
"""
WHEEL = "htmail-0.1.0-py3-none-any.whl"
SDIST = "htmail-0.1.0.tar.gz"


def make_wheel(dist, text):
    with zipfile.ZipFile(dist / WHEEL, "w") as wheel:
        wheel.writestr("htmail/app.py", "")
        wheel.writestr("htmail-0.1.0.dist-info/METADATA", text)


def make_sdist(dist, text):
    """setuptools puts a second PKG-INFO in the egg-info folder. PyPI reads
    the one at the top, so the other is left broken here."""
    with tarfile.open(dist / SDIST, "w:gz") as sdist:
        for name, body in (("htmail.egg-info/PKG-INFO", "broken"),
                           ("PKG-INFO", text)):
            data = body.encode("utf-8")
            entry = tarfile.TarInfo(f"htmail-0.1.0/{name}")
            entry.size = len(data)
            sdist.addfile(entry, io.BytesIO(data))


@pytest.fixture
def dist(tmp_path):
    folder = tmp_path / "dist"
    folder.mkdir()
    make_wheel(folder, GOOD)
    make_sdist(folder, GOOD)
    return folder


def test_a_good_wheel_and_sdist_pass(dist, capsys):
    (dist / ".gitignore").write_text("*\n")
    assert mc.main([str(dist)]) == 0
    assert capsys.readouterr().out == (
        f"metadata check: {WHEEL} ok\nmetadata check: {SDIST} ok\n")


@pytest.mark.parametrize("make, name", [(make_wheel, WHEEL),
                                        (make_sdist, SDIST)])
@pytest.mark.parametrize("old, new, said", [
    ("# htmail\n", "", "no README"),
    ("# htmail\n", " \n\n", "no README"),
    ("Description-Content-Type: text/markdown\n", "", "not Markdown"),
    ("text/markdown", "text/x-rst", "not Markdown"),
    ("text/markdown", "text/html", "description-content-type"),
    ("Version: 0.1.0", "Version: first", "version"),
    ("Name: htmail\n", "", "name"),
    ("flask>=3.0", "flask>=>3", "requires-dist"),
    (">=3.11", "three", "requires-python"),
    ("License-Expression: MIT", "License-Expression: NOPE", "license"),
    ("License-Expression:", "Nonsense-Field:", "nonsense-field"),
])
def test_broken_metadata_is_refused(dist, capsys, make, name, old, new, said):
    assert GOOD.count(old) == 1
    make(dist, GOOD.replace(old, new))
    assert mc.main([str(dist)]) == 1
    error = capsys.readouterr().err
    assert error.startswith(f"metadata check: {name}: ")
    assert said in error


def test_a_build_without_metadata_is_refused(dist, capsys):
    with zipfile.ZipFile(dist / WHEEL, "w") as wheel:
        wheel.writestr("htmail/app.py", "")
    assert mc.main([str(dist)]) == 1
    assert "has no single METADATA" in capsys.readouterr().err


def test_a_file_that_is_no_build_is_refused(dist, capsys):
    (dist / "notes.txt").write_text("x")
    assert mc.main([str(dist)]) == 1
    assert "notes.txt: not a wheel or an sdist" in capsys.readouterr().err


def test_an_empty_folder_is_refused(tmp_path, capsys):
    """A build that made nothing must not pass for one that is fine."""
    assert mc.main([str(tmp_path)]) == 1
    assert "nothing to check" in capsys.readouterr().err
