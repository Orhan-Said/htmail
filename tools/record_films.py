#!/usr/bin/env python3
"""Record the short product films for the htmail website.

    python tools/record_films.py OUTPUT_DIR [--only NAME ...]

Each film is one scripted Playwright flow through the real app, recorded
with Playwright's own video recorder, then trimmed and transcoded to a muted
H.264 MP4 with ffmpeg. The last half second of each film dissolves into its
own first frame, so a looping player wraps onto the same picture. A poster JPG is written beside each film, and
films.json in OUTPUT_DIR lists them all, with each poster's place in its film
as posterAt (seconds), so a player can start there instead of jumping from
the poster to the opening frame. With --only, the other entries in an
existing films.json are kept.

Every film gets a fresh, empty HTMAIL_HOME, so the real ~/.htmail is never
read or written. The SMTP transport is replaced with one that refuses, so no
mail can leave and no mail server is contacted even if a flow went wrong. The
keychain is an in-memory stand-in, so the app shows its normal keychain mode
while a fake password never lands in the real one. The only outside requests are the preview's remote images and, for the
get-more film, the preset feed named by HTMAIL_PRESET_FEED.

The flows themselves are in film_flows.py.
"""
import argparse
import json
import logging
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from htmail import config

WIDTH, HEIGHT = 1440, 900
FPS = 25
FADE_FRAMES = 12  # the closing dissolve into the first frame: about 0.5s
FADE = FADE_FRAMES / FPS
CRF = 28
POSTER_QUALITY = 4  # ffmpeg's mjpeg -q:v scale; 4 is about JPEG quality 80
MIN_SECONDS, MAX_SECONDS = 8.0, 14.0
FFMPEG = os.environ.get("FFMPEG", "/opt/homebrew/bin/ffmpeg")
FFPROBE = os.environ.get("FFPROBE", str(Path(FFMPEG).with_name("ffprobe")))


def preset_feed_url() -> str:
    """The preset feed the get-more film loads: HTMAIL_PRESET_FEED if set,
    otherwise the app's default feed."""
    return os.environ.get("HTMAIL_PRESET_FEED") or config.DEFAULT_FEED_URL


class FilmError(Exception):
    pass


# ---------- pure helpers (tested in tests/test_record_films.py) ----------

@dataclass
class Clock:
    """Times, in seconds since the video started, that a flow marks.

    The video starts when the page is created, long before the app has
    loaded, so `start` is where the film begins and `end` where it stops.
    `poster` is the moment that best stands for the film.
    """
    origin: float
    start: float | None = None
    end: float | None = None
    poster: float | None = None
    now: Callable[[], float] = field(default=time.monotonic, repr=False)

    def _elapsed(self) -> float:
        return self.now() - self.origin

    def mark_start(self):
        self.start = self._elapsed()

    def mark_poster(self):
        self.poster = self._elapsed()

    def mark_end(self):
        self.end = self._elapsed()


def cut_window(clock: Clock) -> tuple[float, float]:
    """(seek, duration) of the part of the raw video that is the film."""
    if clock.start is None or clock.end is None:
        raise FilmError("the flow did not mark both its start and its end")
    duration = round(clock.end - clock.start, 2)
    if not MIN_SECONDS <= duration <= MAX_SECONDS:
        raise FilmError(f"the film runs {duration:.1f}s; it must run "
                        f"{MIN_SECONDS:.0f}-{MAX_SECONDS:.0f}s")
    return round(clock.start, 2), duration


def poster_offset(clock: Clock, duration: float) -> float:
    """Where the poster frame sits in the trimmed film. Defaults to the
    middle; never the first frame, which may be mid-transition, nor a frame
    of the closing fade, which is half one picture and half another."""
    if clock.poster is None:
        return round(duration / 2, 2)
    offset = clock.poster - (clock.start or 0.0)
    return round(min(max(offset, 0.1), duration - FADE - 0.1), 2)


def poster_frame(offset: float) -> int:
    """Index of the poster frame: the first frame at or after `offset`, the
    one an accurate ffmpeg seek to `offset` has always picked."""
    return math.ceil(round(offset * FPS, 6))


def poster_time(frame: int) -> float:
    """posterAt for `frame`: the middle of its display interval, so a seek
    there shows that frame however the player rounds."""
    return round((frame + 0.5) / FPS, 3)


def loop_graph(duration: float) -> str:
    """The film, with its last FADE seconds dissolving into a still of its
    first frame. The still runs one frame longer than the fade, so the last
    frame is the first frame exactly and the film keeps its length."""
    offset = round(duration - FADE - 1 / FPS, 2)
    return (f"[0:v]fps={FPS},split[film][head];"
            "[head]trim=end_frame=1,setpts=PTS-STARTPTS,"
            f"tpad=stop_mode=clone:stop={FADE_FRAMES}[still];"
            f"[film][still]xfade=transition=fade:duration={FADE}:"
            f"offset={offset},format=yuv420p[out]")


def transcode_args(src: Path, dst: Path, seek: float,
                   duration: float) -> list[str]:
    return [FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-ss", f"{seek:.2f}", "-t", f"{duration:.2f}", "-i", str(src),
            "-filter_complex", loop_graph(duration), "-map", "[out]",
            "-c:v", "libx264", "-preset", "slow", "-crf", str(CRF),
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            "-an", str(dst)]


def poster_args(film: Path, dst: Path, frame: int) -> list[str]:
    """Cut frame number `frame` out of the film, chosen by index rather
    than by time, so the JPG is the frame posterAt names."""
    return [FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(film), "-vf", f"select=eq(n\\,{frame})",
            "-fps_mode", "passthrough", "-frames:v", "1",
            "-q:v", str(POSTER_QUALITY), str(dst)]


def manifest_entry(name: str, duration: float, poster_at: float) -> dict:
    duration = round(duration, 1)
    if not 0 <= poster_at < duration:
        raise FilmError(f"the poster at {poster_at}s is outside the "
                        f"{duration}s film")
    return {"width": WIDTH, "height": HEIGHT, "duration": duration,
            "poster": f"{name}.jpg", "posterAt": poster_at,
            "file": f"{name}.mp4"}


def merge_manifest(existing: dict, fresh: dict) -> dict:
    """Fresh entries replace their namesakes; the rest are kept, so
    re-recording one film does not drop the others. Sorted by name, so the
    file only changes where a film did."""
    merged = {**existing, **fresh}
    return {name: merged[name] for name in sorted(merged)}


def write_manifest(out_dir: Path, fresh: dict) -> Path:
    path = out_dir / "films.json"
    existing = {}
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(merge_manifest(existing, fresh), indent=2)
                    + "\n", encoding="utf-8")
    return path


# ---------- the app under the camera ----------

class RefusingTransport:
    """Stands in for SMTP. Films stop at the review step; if a flow ever
    pressed Send, this is what stops anything leaving."""

    def send(self, *_args):
        raise FilmError("films never send mail")

    def check(self, *_args):
        raise FilmError("films never contact a mail server")


class MemoryKeyring:
    """The keychain as the app sees it, kept in a dict for one film. Same
    shape as FakeKeyring in tests/test_credential_snapshot.py."""

    def __init__(self):
        self.store = {}

    def set_password(self, service, name, password):
        self.store[(service, name)] = password

    def get_password(self, service, name):
        return self.store.get((service, name))

    def delete_password(self, service, name):
        self.store.pop((service, name), None)


@contextmanager
def running_app(feed_url: str):
    """The real app on 127.0.0.1, with its own empty home."""
    from werkzeug.serving import make_server

    import htmail.app as app_module
    from htmail.mail import accounts

    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    home = tempfile.mkdtemp(prefix="htmail-film-")
    saved = {k: os.environ.get(k) for k in ("HTMAIL_HOME",
                                            "HTMAIL_PRESET_FEED")}
    os.environ["HTMAIL_HOME"] = home
    os.environ["HTMAIL_PRESET_FEED"] = feed_url
    app_module.TRANSPORT = RefusingTransport()
    accounts._keyring = MemoryKeyring()  # never the real keychain
    server = make_server("127.0.0.1", 0, app_module.create_app(),
                         threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/"
    finally:
        server.shutdown()
        thread.join(timeout=5)
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(home, ignore_errors=True)


def run(args: list[str]):
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    if result.returncode:
        raise FilmError(f"{Path(args[0]).name} failed: {result.stderr.strip()}")
    return result.stdout


def probe_duration(path: Path) -> float:
    out = run([FFPROBE, "-v", "error", "-show_entries", "format=duration",
               "-of", "default=noprint_wrappers=1:nokey=1", str(path)])
    return float(out.strip())


def record(name: str, flow, browser, out_dir: Path, scratch: Path) -> dict:
    """Run one flow on camera and write <name>.mp4 and <name>.jpg."""
    raw_dir = scratch / name
    with running_app(preset_feed_url()) as url:
        context = browser.new_context(
            viewport={"width": WIDTH, "height": HEIGHT},
            device_scale_factor=1,
            color_scheme="light",
            record_video_dir=str(raw_dir),
            record_video_size={"width": WIDTH, "height": HEIGHT},
        )
        from film_flows import CURSOR_SCRIPT
        context.add_init_script(CURSOR_SCRIPT)
        page = context.new_page()
        clock = Clock(origin=time.monotonic())
        try:
            page.goto(url)
            flow(page, clock)
        finally:
            context.close()
        raw = Path(page.video.path())

    seek, duration = cut_window(clock)
    film = out_dir / f"{name}.mp4"
    run(transcode_args(raw, film, seek, duration))
    actual = probe_duration(film)
    frame = poster_frame(poster_offset(clock, actual))
    run(poster_args(film, out_dir / f"{name}.jpg", frame))
    return manifest_entry(name, actual, poster_time(frame))


def main(argv=None) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from film_flows import FLOWS

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--only", nargs="+", choices=sorted(FLOWS),
                        metavar="NAME",
                        help=f"record only these: {', '.join(FLOWS)}")
    args = parser.parse_args(argv)

    if not Path(FFMPEG).exists():
        print(f"ffmpeg not found at {FFMPEG}; set FFMPEG", file=sys.stderr)
        return 2
    from playwright.sync_api import sync_playwright

    # The details sheet shows the Date header, which carries the local UTC
    # offset. A public film should not say where it was recorded.
    os.environ["TZ"] = "UTC"
    time.tzset()

    out_dir = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    names = args.only or list(FLOWS)
    with tempfile.TemporaryDirectory(prefix="htmail-raw-") as scratch, \
            sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            for name in names:
                entry = record(name, FLOWS[name], browser, out_dir,
                               Path(scratch))
                size = (out_dir / entry["file"]).stat().st_size
                print(f"{name}: {entry['duration']}s, "
                      f"{size / 1024 / 1024:.2f} MB")
                # After every film, so a later failure keeps this one listed.
                write_manifest(out_dir, {name: entry})
        finally:
            browser.close()
    print(f"wrote {out_dir / 'films.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
