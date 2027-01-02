"""The tools the release build installs, locked by hash.

release.yml installs tools/release-requirements.txt with --require-hashes,
so pip refuses any file whose hash the lock does not list, and builds
without isolation, so the setuptools that builds the wheel is the locked one
and not whatever setuptools>=77 resolves to on the day. The .in file says
what was asked for; uv pip compile wrote the .txt from it.
"""
import re
import tomllib

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from tests.paths import REPO_ROOT

TOOLS = REPO_ROOT / "tools"
HASH = re.compile(r"--hash=sha256:[0-9a-f]{64}")


def entries(text):
    """Each requirement of a requirements file with its options, one string
    per requirement, continuation lines joined and comments dropped."""
    joined = re.sub(r"\\\n", " ", text)
    lines = (re.sub(r"(^|\s)#.*$", "", line).strip()
             for line in joined.splitlines())
    return [line for line in lines if line]


def locked():
    """The lock as {name: (version, number of hashes)}."""
    pins = {}
    for entry in entries((TOOLS / "release-requirements.txt").read_text(
            encoding="utf-8")):
        spec = entry.split(" --hash=")[0]
        requirement = Requirement(spec)
        (specifier,) = requirement.specifier
        assert specifier.operator == "==", entry
        pins[canonicalize_name(requirement.name)] = (
            specifier.version, len(HASH.findall(entry)))
    return pins


def test_the_lock_asks_for_exact_build_tools():
    asked = entries((TOOLS / "release-requirements.in").read_text(
        encoding="utf-8"))
    assert [Requirement(line).name for line in asked] == [
        "build", "packaging", "setuptools"]
    for line in asked:
        assert re.fullmatch(r"[a-z]+==\d+(\.\d+)+", line), line


def test_every_locked_requirement_has_a_pinned_version_and_hashes():
    pins = locked()
    assert pins["build"][0] == "1.6.1"
    assert pins["packaging"][0] == "26.4"
    for name, (_, hashes) in pins.items():
        assert hashes >= 1, name


def test_the_lock_matches_what_it_was_asked_for():
    pins = locked()
    for line in entries((TOOLS / "release-requirements.in").read_text(
            encoding="utf-8")):
        requirement = Requirement(line)
        (specifier,) = requirement.specifier
        assert pins[canonicalize_name(requirement.name)][0] == (
            specifier.version), line


def test_the_locked_setuptools_meets_the_projects_build_requirements():
    """With --no-isolation the build uses what the lock installed, so every
    build requirement in pyproject.toml must be in the lock, at a version
    that satisfies it."""
    with open(REPO_ROOT / "pyproject.toml", "rb") as handle:
        requires = tomllib.load(handle)["build-system"]["requires"]
    pins = locked()
    for line in requires:
        requirement = Requirement(line)
        version, _ = pins[canonicalize_name(requirement.name)]
        assert requirement.specifier.contains(version), (line, version)
