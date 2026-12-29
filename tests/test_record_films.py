"""The film recorder's bookkeeping: where a film is cut, where its poster
comes from, and what films.json says. The recording itself needs a browser
and is checked by watching the films, not here."""
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.paths import REPO_ROOT

_spec = importlib.util.spec_from_file_location(
    "record_films", REPO_ROOT / "tools" / "record_films.py")
films = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(films)


def clock_at(start, end, poster=None):
    return films.Clock(origin=0.0, start=start, end=end, poster=poster)


class TestCutWindow:
    def test_cuts_from_the_start_mark_to_the_end_mark(self):
        assert films.cut_window(clock_at(3.217, 13.5)) == (3.22, 10.28)

    def test_refuses_a_flow_that_forgot_a_mark(self):
        with pytest.raises(films.FilmError, match="start and its end"):
            films.cut_window(clock_at(2.0, None))

    def test_refuses_a_film_longer_than_fourteen_seconds(self):
        with pytest.raises(films.FilmError, match="runs 17.5s"):
            films.cut_window(clock_at(1.0, 18.5))

    def test_refuses_a_film_shorter_than_eight_seconds(self):
        with pytest.raises(films.FilmError, match="runs 5.0s"):
            films.cut_window(clock_at(1.0, 6.0))


class TestClock:
    def test_marks_are_seconds_since_the_video_began(self):
        ticks = iter([12.0, 14.5, 20.0])
        clock = films.Clock(origin=10.0, now=lambda: next(ticks))
        clock.mark_start()
        clock.mark_poster()
        clock.mark_end()
        assert (clock.start, clock.poster, clock.end) == (2.0, 4.5, 10.0)


class TestPosterOffset:
    def test_is_measured_from_the_start_of_the_film(self):
        assert films.poster_offset(clock_at(3.0, 13.0, poster=7.5), 10.0) == 4.5

    def test_defaults_to_the_middle(self):
        assert films.poster_offset(clock_at(3.0, 13.0), 10.0) == 5.0

    def test_never_takes_a_frame_from_the_closing_fade(self):
        # The last 0.48s dissolve into the opening frame; 0.1s clear of that.
        assert films.poster_offset(clock_at(3.0, 13.0, poster=20.0), 10.0) == 9.42

    def test_never_takes_the_first_frame(self):
        assert films.poster_offset(clock_at(3.0, 13.0, poster=1.0), 10.0) == 0.1


class TestPosterFrame:
    """The poster is the first frame at or after the poster offset, as
    ffmpeg's accurate seek has always picked it; posterAt is the middle of
    that frame, so a browser seek there shows exactly the poster."""

    def test_an_offset_on_a_frame_boundary_takes_that_frame(self):
        assert films.poster_frame(10.72) == 268
        assert films.poster_frame(0.0) == 0

    def test_an_offset_between_frames_takes_the_next_one(self):
        assert films.poster_frame(5.61) == 141
        assert films.poster_frame(5.57) == 140

    def test_float_noise_does_not_skip_a_frame(self):
        # 0.28 * 25 is 7.000000000000001 in floating point.
        assert films.poster_frame(0.28) == 7

    @pytest.mark.parametrize("frame, seconds", [
        (268, 10.74), (214, 8.58), (193, 7.74),
        (119, 4.78), (140, 5.62), (115, 4.62),
    ])
    def test_poster_time_is_the_middle_of_the_frame(self, frame, seconds):
        # The six films as last recorded, measured against their posters.
        assert films.poster_time(frame) == seconds

    def test_a_seek_to_poster_time_lands_on_the_poster_frame(self):
        # A browser shows the frame whose display interval holds currentTime.
        for frame in range(14 * films.FPS):
            assert int(films.poster_time(frame) * films.FPS) == frame


class TestManifest:
    def test_entry_names_its_files_and_rounds_the_duration(self):
        assert films.manifest_entry("send", 9.7333, 4.62) == {
            "width": 1440, "height": 900, "duration": 9.7,
            "poster": "send.jpg", "posterAt": 4.62, "file": "send.mp4"}

    @pytest.mark.parametrize("poster_at", [-0.02, 9.7, 12.0])
    def test_entry_refuses_a_poster_outside_the_film(self, poster_at):
        with pytest.raises(films.FilmError, match="poster"):
            films.manifest_entry("send", 9.7333, poster_at)

    def test_merge_replaces_namesakes_and_keeps_the_rest_sorted(self):
        merged = films.merge_manifest(
            {"send": {"duration": 1.0}, "accounts": {"duration": 2.0}},
            {"send": {"duration": 9.0}, "compose": {"duration": 3.0}})
        assert merged == {"accounts": {"duration": 2.0},
                          "compose": {"duration": 3.0},
                          "send": {"duration": 9.0}}
        assert list(merged) == ["accounts", "compose", "send"]

    def test_write_keeps_films_that_were_not_re_recorded(self, tmp_path):
        (tmp_path / "films.json").write_text(
            json.dumps({"presets": films.manifest_entry("presets", 8.9, 4.78)}))
        path = films.write_manifest(
            tmp_path, {"send": films.manifest_entry("send", 9.7, 4.62)})
        written = json.loads(path.read_text())
        assert sorted(written) == ["presets", "send"]
        assert written["presets"]["duration"] == 8.9
        assert written["send"]["file"] == "send.mp4"

    def test_write_starts_a_new_file(self, tmp_path):
        films.write_manifest(tmp_path,
                             {"send": films.manifest_entry("send", 9, 4.62)})
        assert json.loads((tmp_path / "films.json").read_text()) == {
            "send": {"width": 1440, "height": 900, "duration": 9,
                     "poster": "send.jpg", "posterAt": 4.62,
                     "file": "send.mp4"}}


def test_transcode_is_muted_h264_that_starts_streaming_at_once():
    args = films.transcode_args(Path("in.webm"), Path("out.mp4"), 3.2, 10.0)
    assert args[args.index("-ss") + 1] == "3.20"
    assert args[args.index("-t") + 1] == "10.00"
    assert args[args.index("-c:v") + 1] == "libx264"
    assert args[args.index("-pix_fmt") + 1] == "yuv420p"
    assert args[args.index("-movflags") + 1] == "+faststart"
    assert args[args.index("-crf") + 1] == "28"
    assert "-an" in args
    assert args[-1] == "out.mp4"


def test_transcode_reads_only_the_film_and_fades_its_tail_into_its_start():
    args = films.transcode_args(Path("in.webm"), Path("out.mp4"), 3.2, 10.0)
    # -t before -i bounds the input, so the fade's offset counts from the cut.
    assert args.index("-t") < args.index("-i")
    graph = args[args.index("-filter_complex") + 1]
    assert graph == (
        "[0:v]fps=25,split[film][head];"
        "[head]trim=end_frame=1,setpts=PTS-STARTPTS,"
        "tpad=stop_mode=clone:stop=12[still];"
        "[film][still]xfade=transition=fade:duration=0.48:offset=9.48,"
        "format=yuv420p[out]")
    assert args[args.index("-map") + 1] == "[out]"


def test_the_refusing_transport_never_sends_or_connects():
    transport = films.RefusingTransport()
    with pytest.raises(films.FilmError, match="never send"):
        transport.send({}, "pw", object())
    with pytest.raises(films.FilmError, match="never contact"):
        transport.check({}, "pw")


def test_preset_feed_url_uses_env_override_or_default(monkeypatch):
    from htmail import config

    monkeypatch.delenv("HTMAIL_PRESET_FEED", raising=False)
    assert films.preset_feed_url() == config.DEFAULT_FEED_URL

    custom = "https://example.com/presets/index.json"
    monkeypatch.setenv("HTMAIL_PRESET_FEED", custom)
    assert films.preset_feed_url() == custom

    monkeypatch.setenv("HTMAIL_PRESET_FEED", "")
    assert films.preset_feed_url() == config.DEFAULT_FEED_URL


@pytest.mark.e2e
@pytest.mark.skipif(not Path(films.FFMPEG).exists()
                    and shutil.which("ffmpeg") is None,
                    reason="needs ffmpeg")
def test_transcode_and_poster_with_real_ffmpeg(tmp_path, monkeypatch):
    ffmpeg = films.FFMPEG if Path(films.FFMPEG).exists() \
        else shutil.which("ffmpeg")
    monkeypatch.setattr(films, "FFMPEG", ffmpeg)
    monkeypatch.setattr(films, "FFPROBE",
                        str(Path(ffmpeg).with_name("ffprobe")))
    raw = tmp_path / "raw.webm"
    subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc=size=320x200:rate=25:duration=6",
                    "-c:v", "libvpx", str(raw)], check=True)

    film = tmp_path / "clip.mp4"
    films.run(films.transcode_args(raw, film, 1.0, 4.0))
    assert films.probe_duration(film) == pytest.approx(4.0, abs=0.1)

    poster = tmp_path / "clip.jpg"
    films.run(films.poster_args(film, poster, 50))
    assert poster.read_bytes()[:2] == b"\xff\xd8"  # a JPEG


GRAY = (160, 100)  # frames are compared as small grayscale images


def gray_frames(ffmpeg: str, path: Path) -> list[bytes]:
    """Every frame of `path` (a film or a single JPEG), decoded to gray."""
    out = subprocess.run(
        [ffmpeg, "-loglevel", "error", "-i", str(path),
         "-vf", f"scale={GRAY[0]}:{GRAY[1]}", "-f", "rawvideo",
         "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    size = GRAY[0] * GRAY[1]
    return [out[i:i + size] for i in range(0, len(out), size)]


def distance(a: bytes, b: bytes) -> int:
    return sum(abs(x - y) for x, y in zip(a, b))


def closest_frame(frames: list[bytes], image: bytes) -> int:
    scores = sorted((distance(f, image), i) for i, f in enumerate(frames))
    (best, index), (runner_up, _) = scores[0], scores[1]
    assert best < runner_up / 2, "the frames are too alike to tell apart"
    return index


@pytest.mark.e2e
@pytest.mark.skipif(not Path(films.FFMPEG).exists()
                    and shutil.which("ffmpeg") is None,
                    reason="needs ffmpeg")
@pytest.mark.parametrize("offset", [1.72, 2.13])
def test_poster_at_names_the_frame_the_poster_was_cut_from(
        tmp_path, monkeypatch, offset):
    ffmpeg = films.FFMPEG if Path(films.FFMPEG).exists() \
        else shutil.which("ffmpeg")
    monkeypatch.setattr(films, "FFMPEG", ffmpeg)
    raw = tmp_path / "raw.webm"
    # testsrc scrolls a gradient, so no two frames look the same.
    subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc=size=320x200:rate=25:duration=4",
                    "-c:v", "libvpx", str(raw)], check=True)
    film = tmp_path / "clip.mp4"
    films.run(films.transcode_args(raw, film, 0.0, 3.0))
    frames = gray_frames(ffmpeg, film)

    frame = films.poster_frame(offset)
    poster = tmp_path / "clip.jpg"
    films.run(films.poster_args(film, poster, frame))
    assert closest_frame(frames, gray_frames(ffmpeg, poster)[0]) == frame

    # Where a browser lands when it seeks to posterAt.
    assert int(films.poster_time(frame) * films.FPS) == frame

    # The frame an accurate -ss seek to the offset picks, which is how the
    # poster was chosen before posterAt existed: a re-record keeps it.
    legacy = tmp_path / "legacy.jpg"
    films.run([ffmpeg, "-loglevel", "error", "-y", "-ss", f"{offset:.2f}",
               "-i", str(film), "-frames:v", "1", str(legacy)])
    assert closest_frame(frames, gray_frames(ffmpeg, legacy)[0]) == frame


@pytest.mark.e2e
@pytest.mark.skipif(not Path(films.FFMPEG).exists()
                    and shutil.which("ffmpeg") is None,
                    reason="needs ffmpeg")
def test_a_film_ends_on_its_first_frame_so_the_loop_has_no_seam(
        tmp_path, monkeypatch):
    ffmpeg = films.FFMPEG if Path(films.FFMPEG).exists() \
        else shutil.which("ffmpeg")
    monkeypatch.setattr(films, "FFMPEG", ffmpeg)
    raw = tmp_path / "raw.webm"
    subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc=size=320x200:rate=25:duration=6",
                    "-c:v", "libvpx", str(raw)], check=True)
    film = tmp_path / "clip.mp4"
    films.run(films.transcode_args(raw, film, 1.0, 4.0))
    frames = gray_frames(ffmpeg, film)

    assert len(frames) == 4 * films.FPS
    # The last frame is the opening frame again, not the recording's end.
    # (The fade frames before it are blends of the two, so leave them out.)
    before_fade = frames[:len(frames) - 1 - films.FADE_FRAMES]
    distances = [distance(f, frames[-1]) for f in before_fade]
    assert distances.index(min(distances)) == 0
    assert distances[0] < distances[-1] / 10
