"""The release check that the built-in presets' pictures are online.

A release cannot be taken back, and the presets in it point at the website.
Released before its pictures are there, every email made from one has holes
in it: tools/check_pictures.py stops that in release.yml, before the build.
"""
import json
import subprocess
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import yaml

from htmail.render.document import iter_blocks
from tests.feed_packs import ART_URL, png, png_header, png_of, tool, write_preset
from tests.paths import REPO_ROOT

SCRIPT = REPO_ROOT / "tools" / "check_pictures.py"
BUILT_IN = REPO_ROOT / "htmail" / "presets"
WHOLE = (200, "image/png", png())


@pytest.fixture(scope="module")
def checker():
    return tool("check_pictures")


@contextmanager
def website(*answers):
    """Gives these (status, type, body) answers in turn, the last one for
    good, and yields its address and the requests it got."""
    left, asked = list(answers), []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append((self.path, self.headers["User-Agent"]))
            status, kind, body = left.pop(0) if len(left) > 1 else left[0]
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}/hero.png", asked
    finally:
        httpd.shutdown()
        thread.join(timeout=5)
        httpd.server_close()


@pytest.fixture
def presets(tmp_path):
    write_preset(tmp_path, "one", "One", pictures=[
        ART_URL + "a.png", "https://placehold.co/1200x800",
        ART_URL + "b.png"])
    write_preset(tmp_path, "two", "Two", pictures=[ART_URL + "b.png"])
    return tmp_path


class TestWhichPictures:
    def test_htmails_own_each_once_with_who_shows_it(self, checker, presets):
        assert checker.pictures(presets) == {
            ART_URL + "a.png": ["one"], ART_URL + "b.png": ["one", "two"]}

    def test_none_is_missed_in_the_presets_that_ship(self, checker):
        shown = {
            block["src"] for path in BUILT_IN.glob("*.json")
            for _, block in iter_blocks(json.loads(path.read_text("utf-8")))
            if block["type"] == "image"}
        assert set(checker.pictures(BUILT_IN)) == {
            url for url in shown if "placehold.co" not in url}
        assert len(checker.pictures(BUILT_IN)) == 18

    def test_a_folder_without_presets_is_a_mistake(self, checker, tmp_path):
        with pytest.raises(SystemExit, match="no presets"):
            checker.pictures(tmp_path)


class TestOnePicture:
    def test_a_whole_one_is_fine(self, checker):
        with website(WHOLE) as (url, asked):
            assert checker.trouble(url) is None
        assert asked == [("/hero.png", "htmail-release-check")]

    @pytest.mark.parametrize("answer, said", [
        ((404, "text/html", b"<h1>Not found</h1>"), "404"),
        ((200, "text/html", b"<h1>Not found</h1>"), "text/html"),
        ((200, "image/png", b"<h1>Not found</h1>"), "not a PNG"),
        ((200, "image/png", png()[:-20]), "cut short"),
        ((200, "image/png", png_of(png_header(3, 2))), "no whole picture"),
        ((200, "application/octet-stream", png()), "octet-stream")])
    def test_anything_else_is_not(self, checker, answer, said):
        with website(answer) as (url, asked):
            assert said in checker.trouble(url, pause=0)
        assert len(asked) == 1

    def test_a_passing_failure_is_asked_again(self, checker):
        busy = (503, "text/plain", b"busy")
        with website(busy, busy, WHOLE) as (url, asked):
            assert checker.trouble(url, pause=0) is None
        assert len(asked) == 3

    def test_but_not_for_ever(self, checker):
        with website((503, "text/plain", b"busy")) as (url, asked):
            assert "503" in checker.trouble(url, pause=0)
        assert len(asked) == checker.ATTEMPTS

    def test_a_website_that_does_not_answer(self, checker):
        with website(WHOLE) as (url, _):
            pass
        assert "could not be fetched" in checker.trouble(url, pause=0)

    def test_one_far_too_big_is_not_read_to_the_end(self, checker,
                                                    monkeypatch):
        monkeypatch.setattr(checker, "MOST_BYTES", 100)
        with website(WHOLE) as (url, _):
            assert "over 100 bytes" in checker.trouble(url)


class TestTheCommand:
    def test_it_names_every_missing_picture_and_who_shows_it(
            self, checker, presets, capsys):
        found = checker.main([str(presets)], trouble=lambda url: (
            "the website answered 404" if url.endswith("b.png") else None))
        assert found == 1
        said = capsys.readouterr().err
        assert f"{ART_URL}b.png (one, two): the website answered 404" in said
        assert "a.png" not in said
        assert "1 of 2" in said

    def test_it_passes_when_all_are_there(self, checker, presets, capsys):
        assert checker.main([str(presets)], trouble=lambda url: None) == 0
        assert "2 pictures" in capsys.readouterr().out

    def test_it_needs_nothing_installed(self, tmp_path):
        """release.yml runs it before the build, in a bare Python."""
        write_preset(tmp_path, "plain", "Plain")
        result = subprocess.run(
            [sys.executable, "-S", str(SCRIPT), str(tmp_path)],
            capture_output=True, text=True, check=False, cwd=tmp_path)
        assert result.returncode == 0, result.stderr
        assert "0 pictures" in result.stdout


def test_every_release_and_rehearsal_checks_them_before_it_builds():
    workflow = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(
            encoding="utf-8"))
    steps = workflow["jobs"]["build"]["steps"]
    (at,) = [n for n, step in enumerate(steps)
             if "check_pictures.py" in step.get("run", "")]
    assert steps[at] == {
        "name": "Check the presets' pictures are online",
        "run": "python tools/check_pictures.py htmail/presets"}
    names = [step.get("name") for step in steps]
    assert at < names.index("Build")
    assert any(step.get("uses", "").startswith("actions/setup-python@")
               for step in steps[:at])


def test_the_guide_says_when_to_put_them_online():
    guide = " ".join((REPO_ROOT / "docs" / "releasing.md").read_text(
        encoding="utf-8").split())
    release = guide.split("## Each release", 1)[1]
    assert "python3.12 tools/check_pictures.py htmail/presets" in release
    assert "*Check the presets' pictures are online*" in release
