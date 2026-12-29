"""Every Python file the repository tracks stays within 800 lines, the
cap the project's style sets, so that one file holds one concern a
reader can keep in mind."""
import subprocess
from pathlib import Path

from tests.paths import REPO_ROOT

MOST_LINES = 800
# Files over the cap before this test held them to it, each with the lines
# it had then. None may grow, and each comes off the list once a split
# brings it within the cap. tests/test_hardening.py (1607 lines) came off
# when it was split into the tests/test_hardening_*.py modules.
OVER: dict[str, int] = {}


def tracked_python(root: Path = REPO_ROOT) -> list[str]:
    """The path of each .py file git tracks under root. -z ends each path
    with a NUL and leaves it as it is, so a space or a newline in one does
    not split it."""
    listed = subprocess.run(["git", "ls-files", "-z", "--", "*.py"],
                            cwd=root, capture_output=True, text=True,
                            check=True).stdout
    return [path for path in listed.split("\0") if path]


def lines(path: str) -> int:
    return len((REPO_ROOT / path).read_text(encoding="utf-8").splitlines())


def test_every_python_file_is_within_the_cap():
    paths = tracked_python()
    assert "tools/release_check.py" in paths
    over = {path: lines(path) for path in paths
            if path not in OVER and lines(path) > MOST_LINES}
    assert over == {}


def test_a_path_with_a_space_or_a_newline_stays_whole(tmp_path):
    names = ["a b.py", "c\nd.py", "e.py"]
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for name in names:
        (tmp_path / name).write_text("", encoding="utf-8")
    subprocess.run(["git", "add", "--", *names], cwd=tmp_path, check=True)
    assert sorted(tracked_python(tmp_path)) == sorted(names)


def test_each_file_let_over_the_cap_is_still_over_it_and_has_not_grown():
    """A file split within the cap comes off the list, so the cap holds it
    again, and one still over it may not grow."""
    assert {path: lines(path) for path, most in OVER.items()
            if not MOST_LINES < lines(path) <= most} == {}
