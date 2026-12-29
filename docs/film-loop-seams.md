# Film loop seams: finding and fix

Status: implemented in `tools/record_films.py` and `tools/film_flows.py`.
The published films are not re-recorded yet.

The website plays each film from `tools/record_films.py` on a loop. Three of
the six jump visibly when the loop wraps from the last frame back to the
first.

## Measurements

SSIM between the last and the first frame of each film as currently
published (1.0 is identical; at CRF 28 two identical screens re-encoded as
different frame types score about 0.98):

| Film     | Duration | Seam SSIM |
|----------|---------:|----------:|
| accounts |   12.5 s |     0.789 |
| compose  |   11.3 s |     0.908 |
| get-more |    9.9 s |     0.850 |
| send     |    9.1 s |     0.982 |
| presets  |    8.4 s |     0.985 |
| preview  |   12.2 s |     0.978 |

## Why the three films jump

Every film starts on the same screen: the Event invite preset, no dialog
open, "No account yet" in From, and the pointer at `REST` (620, 298). The
three good films end there too: `presets` clicks Event invite again and
rests, `preview` switches the theme back to auto and rests, and `send` closes
the details sheet (only the To address it typed is left).

The other three end somewhere else, because each film's point is a change
that persists:

- **accounts** ends with the Accounts dialog still open over the editor,
  the saved Demo account listed in it, From reading "Demo", and the pointer
  at (900, 300). The flow never presses Close. This is the worst seam: a
  whole modal sheet appears and disappears in one frame.
- **compose** ends with the four edits it made (subject, heading "Spring
  Meetup", " Bring a friend." on the paragraph, RSVP moved above the
  paragraph) and the pointer on the RSVP block's Move up button. The flow
  has no way back: undoing four edits on camera would be a second film, and
  clicking the Event invite preset raises the "Discard the changes to
  this email?" confirm.
- **get-more** ends with the Black Friday preset loaded, so the editor and
  the preview both show different content, and a new Downloaded section in
  the sidebar pushes Save and Get more and the Elements list down. The
  pointer is already at rest.

So no flow change alone can return these three to their opening state: the
saved account, the edits and the installed preset are what the films show.

## Fix

Two parts. The first does most of the work; the second removes the
double exposure the first would show in accounts and compose.

### 1. Crossfade every film's tail into its own first frame (recorder)

`transcode_args` ends each film with a 12-frame (0.48 s) dissolve into a
still of its first frame, so the last frame of the file is the first frame
and the loop wraps on identical pictures. `loop_graph` builds the ffmpeg
filter graph:

```
[0:v]fps=25,split[film][head];
[head]trim=end_frame=1,setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop=12[still];
[film][still]xfade=transition=fade:duration=0.48:offset=DURATION-0.52
```

The still runs one frame longer than the fade so the final frame is pure
still; with a still exactly as long as the fade, the last frame is only 96%
of the way there (measured: seam 0.972 instead of 0.977). The fade is a
whole number of frames because a 0.5 s fade (12.5 frames) made every film
one frame longer than its cut. `-t` now comes before `-i`, so the input is
bounded and the fade offset counts from the cut.

Prototype of a 0.5 s fade, applied to the published MP4s rather than a
re-record:

| Film     | Seam before | Seam after |
|----------|------------:|-----------:|
| accounts |       0.789 |      0.977 |
| compose  |       0.908 |      0.980 |
| get-more |       0.850 |      0.979 |
| send     |       0.982 |      0.984 |
| presets  |       0.985 |      0.987 |
| preview  |       0.978 |      0.981 |

All six then sit at the codec floor. Applying the fade to every film keeps
the recorder uniform and does no harm to the three that already loop.

The poster stays out of the fade: `poster_offset` clamps to
`duration - FADE - 0.1` instead of `duration - 0.1`, so `posterAt` never
names a half-dissolved frame. No film's current poster is near its tail.

### 2. End accounts and compose with the pointer at rest (flows)

The mid-fade frame of the prototype shows why the fade alone is not enough:
in accounts the dialog ghosts over the editor and two pointers appear, one
fading out at (900, 300) and one fading in at `REST`. A dissolve of content
reads as a reset; two pointers read as a glitch.

- **accounts**: after the poster mark, hold `SHORT`, click the dialog's
  Close button, wait for the dialog to close, `hand.rest()`, hold `LONG`.
  What the fade then has to hide is the From select ("Demo" against "No
  account yet") and the small footer shift it causes. To stay under the
  14 s cap, the beat after the dialog opens is `SHORT` instead of `BEAT`.
- **compose**: the Move up click is followed by `hand.rest()` before the
  final hold. The edits dissolve back to the original email, which reads as
  the demo starting over.
- **get-more**: no flow change; the pointer already rests, and the fade
  covers the preset and sidebar change.

The final hold in every flow must be at least the fade length plus a beat,
since the fade plays over the end of it. The `film_flows.py` docstring says
so; every flow ends on a hold of `LONG` or more except `preview`, which
holds `SHORT` on a screen identical to its opening one.

### Result

All six films recorded with the fix into a scratch directory (not
published). Each poster JPG is byte-identical to the frame at its
`posterAt`:

| Film     | Duration | Seam SSIM | posterAt |
|----------|---------:|----------:|---------:|
| accounts |   13.6 s |     0.980 |    10.34 |
| compose  |   12.0 s |     0.979 |     8.46 |
| get-more |   10.9 s |     0.969 |     8.70 |
| presets  |    8.5 s |     0.987 |     4.78 |
| preview  |   12.0 s |     0.985 |     5.46 |
| send     |    9.1 s |     0.985 |     4.62 |

get-more's last and first frames look the same; its lower score is
encoding noise on a busier screen. Mid-fade, accounts and compose show one
pointer, and accounts no longer ghosts its dialog. The flows run in real
time, so durations and `posterAt` move by a few frames from one recording to
the next (preview: 5.62 published, 5.46 here, with no flow change).

### Alternatives considered

- **End on the opening state only (no fade).** Not reachable for these
  three, as above. Deleting the account or reloading the preset on camera
  would add seconds and undo the thing each film demonstrates.
- **Fade in the browser instead of the file.** The portfolio's `Film`
  component could dissolve at the loop point, but then every consumer of
  the MP4s has to repeat it, and the poster/`posterAt` start already
  depends on the file alone.
- **Longer fade (1 s).** Smoother, but it eats twice as much of the final
  hold, and 0.5 s already brings the seam to the codec floor.

## Verifying a re-record

For each film, decode frame 0 and the last frame and compare them with
ffmpeg's `ssim` filter; every film should score at least 0.97. Also check
that the poster JPG is byte-identical to frame `int(posterAt * 25)` cut with
`poster_args`, as `tests/test_record_films.py` does for a synthetic film.
