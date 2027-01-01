"""Pictures in the published feed: tools/publish_feed.py --art DIR.

The pictures live on the website only, at art/ beside the manifest, and an
email that was sent keeps pointing at them. So a preset whose picture is
missing or broken is refused before anything is written, and so is a picture
that would change one already published.
"""
import errno
import importlib.util
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

import pytest

from tests.feed_packs import (
    ART_URL,
    build,
    png,
    png_header,
    png_of,
    tool,
    write_preset,
)
from tests.test_publish_feed import listing, publish

HERO = "christmas-garland-hero.png"
RED, GREEN = png(rgb=(200, 16, 46)), png(rgb=(0, 128, 64))


@pytest.fixture
def source(tmp_path):
    """A pack of one illustrated preset."""
    directory = tmp_path / "source"
    directory.mkdir()
    write_preset(directory, "christmas-garland", "Christmas: Garland",
                 pictures=[ART_URL + HERO])
    build(directory)
    return directory


@pytest.fixture
def target(tmp_path):
    out = tmp_path / "site" / "presets"
    out.mkdir(parents=True)
    return out


@pytest.fixture
def art(tmp_path):
    directory = tmp_path / "art"
    directory.mkdir()
    (directory / HERO).write_bytes(RED)
    return directory


def send(target, source, *args):
    return publish(target, source, "--skip-previews", *args)


def refused(result, target, *words):
    assert result.returncode == 1, result.stdout
    assert "Traceback" not in result.stderr
    for word in (*words, "nothing was written"):
        assert word in result.stderr
    assert "index.json" not in listing(target)


class TestCopying:
    def test_only_the_pictures_presets_use_are_copied(self, source, target,
                                                      art):
        (art / "sketch.png").write_bytes(GREEN)
        (art / "notes.txt").write_text("not a picture")
        result = send(target, source, "--art", str(art))
        assert result.returncode == 0, result.stderr
        assert listing(target) == [f"art/{HERO}", "christmas-garland.json",
                                   "index.json"]
        assert (target / "art" / HERO).read_bytes() == RED

    def test_a_published_picture_need_not_be_supplied_again(self, source,
                                                            target, art):
        assert send(target, source, "--art", str(art)).returncode == 0
        result = send(target, source)
        assert result.returncode == 0, result.stderr
        assert (target / "art" / HERO).read_bytes() == RED

    def test_the_same_picture_again_is_allowed(self, source, target, art):
        assert send(target, source, "--art", str(art)).returncode == 0
        assert send(target, source, "--art", str(art)).returncode == 0

    @pytest.mark.parametrize("url", [
        "https://example.com/htmail/presets/art/hero.png",
        "https://orhansaid.com/portrait.png",
        "cid:hero",
    ])
    def test_a_picture_hosted_elsewhere_is_not_checked(self, source, target,
                                                       url):
        write_preset(source, "christmas-garland", "Christmas: Garland",
                     pictures=[url])
        build(source)
        result = send(target, source)
        assert result.returncode == 0, result.stderr
        assert listing(target) == ["christmas-garland.json", "index.json"]

    def test_what_leads_to_a_file_goes_out_after_it(self, target):
        """previews.json names the screenshots, and the manifest the rest."""
        order = []
        publisher = tool("publish_feed")

        def noting(real):
            def put(temporary, path):
                order.append(path.relative_to(target).as_posix())
                real(temporary, path)
            return put

        with mock.patch.object(publisher.os, "replace",
                               noting(publisher.os.replace)), \
                mock.patch.object(publisher.os, "link",
                                  noting(publisher.os.link)):
            publisher.write(target, {
                "index.json": b"{}", "previews/previews.json": b"{}",
                "z.json": b"{}", "art/z.png": RED, "previews/z.png": GREEN})
        assert order == ["art/z.png", "previews/z.png", "z.json",
                         "previews/previews.json", "index.json"]
        assert listing(target) == sorted(order)


class TestAPublishedPictureStays:
    """The check before writing cannot see what another publish, started at
    the same moment, is about to write."""

    def test_one_that_appeared_since_the_check(self, target):
        (target / "art").mkdir()
        (target / "art" / HERO).write_bytes(GREEN)
        publisher = tool("publish_feed")
        with pytest.raises(publisher.Stopped, match=HERO):
            publisher.write(target, {f"art/{HERO}": RED, "index.json": b"{}"})
        assert (target / "art" / HERO).read_bytes() == GREEN
        assert listing(target) == [f"art/{HERO}"]

    def test_the_same_one_is_no_obstacle(self, target):
        (target / "art").mkdir()
        (target / "art" / HERO).write_bytes(RED)
        tool("publish_feed").write(
            target, {f"art/{HERO}": RED, "index.json": b"{}"})
        assert listing(target) == [f"art/{HERO}", "index.json"]

    def test_of_many_at_once_one_gets_the_name(self, target):
        publisher = tool("publish_feed")
        drawn = [png(rgb=(shade, 0, 0)) for shade in range(8)]
        start, ended = threading.Barrier(len(drawn)), {}

        def publish_one(number):
            start.wait()
            try:
                publisher.write(target, {f"art/{HERO}": drawn[number]})
                ended[number] = "published"
            except publisher.Stopped:
                ended[number] = "stopped"

        threads = [threading.Thread(target=publish_one, args=(number,))
                   for number in range(len(drawn))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert len(ended) == len(drawn)
        (winner,) = [n for n, how in ended.items() if how == "published"]
        assert (target / "art" / HERO).read_bytes() == drawn[winner]
        assert listing(target) == [f"art/{HERO}"]

    @pytest.mark.parametrize("there", [None, GREEN])
    def test_on_a_disk_without_hard_links(self, target, there):
        """exFAT, FAT and some network drives."""
        publisher = tool("publish_feed")
        (target / "art").mkdir()
        if there:
            (target / "art" / HERO).write_bytes(there)

        def no_links(*_):
            raise OSError(errno.ENOTSUP, "Operation not supported")

        with mock.patch.object(publisher.os, "link", no_links):
            if there:
                with pytest.raises(publisher.Stopped, match=HERO):
                    publisher.write(target, {f"art/{HERO}": RED})
            else:
                publisher.write(target, {f"art/{HERO}": RED})
        assert (target / "art" / HERO).read_bytes() == (there or RED)
        assert listing(target) == [f"art/{HERO}"]

    def test_it_says_how_far_it_got(self, source, target, art, capsys):
        publisher = tool("publish_feed")
        real = publisher.feed_art.collect

        def collect(*args):
            found = real(*args)
            (target / "art").mkdir()
            (target / "art" / HERO).write_bytes(GREEN)
            return found

        with mock.patch.object(publisher.feed_art, "collect", collect), \
                mock.patch.object(sys, "argv", [
                    "publish_feed.py", str(target), "--source", str(source),
                    "--art", str(art), "--skip-previews"]), \
                pytest.raises(SystemExit) as stop:
            publisher.main()
        assert stop.value.code == 1
        said = capsys.readouterr().err
        assert HERO in said
        assert "still has the presets it had" in said
        assert "nothing was written" not in said
        assert listing(target) == [f"art/{HERO}"]


class TestRefusals:
    def test_a_picture_that_is_nowhere(self, source, target):
        refused(send(target, source), target, "christmas-garland", HERO,
                "--art")
        assert listing(target) == []

    def test_every_missing_picture_is_named_at_once(self, source, target,
                                                    art):
        write_preset(source, "easter-nest", "Easter: Nest", pictures=[
            ART_URL + "easter-nest-hero.png", ART_URL + "easter-nest-close.png"])
        build(source)
        refused(send(target, source, "--art", str(art)), target,
                "easter-nest", "easter-nest-hero.png", "easter-nest-close.png")
        assert listing(target) == []

    @pytest.mark.parametrize("url", [
        ART_URL + "winter/hero.png",
        ART_URL + "../hero.png",
        ART_URL + "../art/" + HERO,
        ART_URL + "%2e%2e/hero.png",
        ART_URL + HERO + "?v=2",
        ART_URL + HERO + "#top",
        ART_URL + ".hidden.png",
        ART_URL + "Hero.png",
        ART_URL + "hero.jpg",
        ART_URL,
        "https://ORHANSAID.com/htmail/presets/art/" + HERO,
        "https://orhansaid.com:443/htmail/presets/art/" + HERO,
        "https://orhansaid.com/htmail//presets/art/" + HERO,
        "https://orhansaid.com/htmail/x/../presets/art/" + HERO,
        "https://orhansaid.com/htmail/presets/Art/" + HERO,
        "https://orhansaid.com/htmail/presets/arts/" + HERO,
        "https://orhansaid.com/htmail/presets/" + HERO,
        "https://orhansaid.com/htmail/Presets/art/" + HERO,
    ])
    def test_a_url_that_is_not_a_plain_filename_in_art(self, source, target,
                                                       art, url):
        """A path would escape the folder, and a query or another spelling
        of the address would miss the picture the check looked at."""
        (art / "hero.jpg").write_bytes(RED)
        (art / "Hero.png").write_bytes(RED)
        write_preset(source, "christmas-garland", "Christmas: Garland",
                     pictures=[url])
        build(source)
        refused(send(target, source, "--art", str(art)), target,
                "christmas-garland", url)
        assert listing(target) == []

    @pytest.mark.parametrize("body", [
        b"", b"\xff\xd8\xff\xe0 a jpeg", RED[:-20],
        RED.replace(b"IDAT", b"IDAX"), RED[:60] + b"\0\0\0" + RED[63:],
        RED + b"notes", png_of(png_header(0, 200), (b"IDAT", b"")),
        png_of(png_header(300, 200), (b"IDAT", b"not packed")),
    ], ids=["empty", "jpeg", "cut-short", "renamed-chunk", "damaged",
            "something-after-it", "no-width", "no-picture-in-it"])
    def test_a_file_that_is_not_a_whole_png(self, source, target, art, body):
        (art / HERO).write_bytes(body)
        refused(send(target, source, "--art", str(art)), target,
                "christmas-garland", HERO, "PNG")
        assert listing(target) == []

    def test_a_published_file_that_is_not_a_png(self, source, target):
        (target / "art").mkdir()
        (target / "art" / HERO).write_bytes(b"<html>not found</html>")
        refused(send(target, source), target, "christmas-garland", HERO, "PNG")

    def test_a_name_that_differs_only_in_case(self, source, target, art):
        """A Mac finds the file under either spelling. The web server that
        serves it does not."""
        (art / HERO).unlink()
        (art / "Christmas-Garland-Hero.png").write_bytes(RED)
        refused(send(target, source, "--art", str(art)), target, HERO)

    def test_a_published_name_that_differs_only_in_case(self, source, target,
                                                        art):
        """On a Mac the new picture would replace the published one. On
        Linux both would fit, and then no Mac could check the site out."""
        (target / "art").mkdir()
        (target / "art" / "Christmas-Garland-Hero.png").write_bytes(GREEN)
        refused(send(target, source, "--art", str(art)), target, HERO,
                "Christmas-Garland-Hero.png", "new name")
        assert listing(target) == ["art/Christmas-Garland-Hero.png"]
        assert (target / "art" / "Christmas-Garland-Hero.png").read_bytes() \
            == GREEN

    def test_a_picture_redrawn_under_a_published_name(self, source, target,
                                                      art):
        """Email already sent points at that address, so this would change
        what is in people's inboxes."""
        assert send(target, source, "--art", str(art)).returncode == 0
        (art / HERO).write_bytes(GREEN)
        write_preset(source, "easter-nest", "Easter: Nest")
        build(source)
        result = send(target, source, "--art", str(art))
        assert result.returncode == 1
        assert HERO in result.stderr
        assert "new name" in result.stderr
        assert "nothing was written" in result.stderr
        assert (target / "art" / HERO).read_bytes() == RED
        assert listing(target) == [f"art/{HERO}", "christmas-garland.json",
                                   "index.json"]

    def test_an_art_folder_that_is_not_there(self, source, target, tmp_path):
        result = send(target, source, "--art", str(tmp_path / "nope"))
        assert result.returncode == 1
        assert "nope is not a directory" in result.stderr
        assert listing(target) == []


class TestReporting:
    def test_a_picture_in_use_is_not_a_leftover(self, source, target, art):
        assert send(target, source, "--art", str(art)).returncode == 0
        result = send(target, source)
        assert HERO not in result.stdout
        assert "already there" not in result.stdout

    def test_a_retired_picture_is_kept_and_reported(self, source, target,
                                                    art):
        (art / "old-hero.png").write_bytes(GREEN)
        write_preset(source, "christmas-old", "Christmas: Old",
                     pictures=[ART_URL + "old-hero.png"])
        build(source)
        assert send(target, source, "--art", str(art)).returncode == 0
        (source / "christmas-old.json").unlink()
        build(source)

        result = send(target, source)
        assert result.returncode == 0, result.stderr
        assert "keep these: emails already sent may still show them: " \
            "art/old-hero.png" in result.stdout
        assert (target / "art" / "old-hero.png").read_bytes() == GREEN


@pytest.fixture
def web():
    """A server on this machine that records what is asked of it."""
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.end_headers()
            self.wfile.write(RED)

        def log_message(self, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}/", asked
    httpd.shutdown()
    thread.join(timeout=5)
    httpd.server_close()


@pytest.mark.e2e
@pytest.mark.skipif(importlib.util.find_spec("playwright") is None,
                    reason="previews need Playwright, which only the browser "
                           "job installs")
class TestPreviews:
    """A picture 300 by 200 adds 200 CSS px of email, 400 px of preview."""

    @staticmethod
    def _page(url):
        return ('<!DOCTYPE html><body style="margin:0"><div style="height:'
                f'100px"></div><img src="{url}" alt="" '
                'style="display:block"></body>')

    def _height(self, url, pictures):
        previews = tool("feed_previews")
        shot = previews.screenshots({"one": self._page(url)}, pictures)["one"]
        return previews.png_size(shot)[1]

    def test_the_feeds_own_picture_is_shown(self):
        url = ART_URL + HERO
        assert self._height(url, {url: RED}) == 600

    @pytest.mark.parametrize("url", [
        ART_URL + HERO + "?v=2", ART_URL + "other.png",
        "https://example.com/" + HERO])
    def test_any_other_address_is_refused(self, url):
        assert self._height(url, {ART_URL + HERO: RED}) == 200

    def test_one_that_does_not_show_stops_the_publish(self):
        """A second net. Chromium shows what it can of a damaged file, so
        the check of the file itself is the strict one."""
        previews = tool("feed_previews")
        url = ART_URL + HERO
        for broken in (b"", png_of(png_header(0, 200))):
            with pytest.raises(previews.PreviewError, match=HERO):
                previews.screenshots({"one": self._page(url)}, {url: broken})

    def test_nothing_reaches_the_network(self, web):
        base, asked = web
        assert self._height(base + HERO, {ART_URL + HERO: RED}) == 200
        assert asked == []

    def test_a_published_preview_shows_the_artwork(self, source, target,
                                                   art):
        (art / "close.png").write_bytes(GREEN)
        write_preset(source, "christmas-two", "Christmas: Two",
                     pictures=[ART_URL + HERO, ART_URL + "close.png"])
        build(source)
        result = publish(target, source, "--art", str(art))
        assert result.returncode == 0, result.stderr
        index = json.loads((target / "previews" / "previews.json").read_text())
        # A second picture's 400 px, and the 20 CSS px under an image block.
        assert (index["christmas-two"]["height"]
                - index["christmas-garland"]["height"]) == 440
