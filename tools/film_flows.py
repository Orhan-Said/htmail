"""The scripted flows behind tools/record_films.py, one per film.

Each flow gets a page already pointed at a fresh app and a Clock. It sets
the scene off camera, calls clock.mark_start(), performs the demo at a
human pace, and calls clock.mark_end(). Everything before the start mark is
cut, so loading frames never reach the film.

The recorder dissolves the last half second of every film into its first
frame, so the loop has no seam. A flow helps that by ending as close to its
opening screen as the demo allows: dialogs closed, the pointer back at
REST, and a final hold the dissolve can play over (LONG, or SHORT when the
screen already matches the opening one).

Headless Chromium draws no mouse pointer, so CURSOR_SCRIPT adds one, and
Hand moves it together with the real mouse. It lives in the top layer,
re-raised whenever a dialog opens, so it stays visible over modal sheets.
"""
import math

BEAT = 900   # ms between steps: long enough to read, short enough to loop
SHORT = 600
LONG = 1200
KEY_DELAY = 55  # ms per key when typing
REST = (620, 298)  # where the pointer waits: the gap between two zones

CURSOR_SCRIPT = """
(() => {
  const install = () => {
    const c = document.createElement('div');
    c.id = 'film-cursor';
    c.setAttribute('popover', 'manual');
    c.style.cssText = [
      'position:fixed', 'inset:auto', 'left:0', 'top:0', 'margin:0',
      'padding:0', 'border:0', 'background:transparent', 'overflow:visible',
      'width:24px', 'height:24px', 'pointer-events:none',
      'transform:translate(-80px,-80px)', 'transition:scale 90ms ease-out',
    ].join(';');
    c.innerHTML = '<svg width="24" height="24" viewBox="0 0 24 24">'
      + '<path d="M3 2l15 11-6.5 1.2L15 21l-3 1.4-3.4-6.9L3 19z" '
      + 'fill="#111" stroke="#fff" stroke-width="1.6" '
      + 'stroke-linejoin="round"/></svg>';
    document.body.append(c);
    const raise = () => {
      try {
        if (c.matches(':popover-open')) c.hidePopover();
        c.showPopover();
      } catch (e) { /* no popover support: stays a plain fixed element */ }
    };
    raise();
    // Driven from Python rather than from mousemove: over the preview the
    // events go to the sandboxed frame, where no script runs.
    window.filmCursor = {
      move(x, y) { c.style.transform = `translate(${x - 3}px,${y - 2}px)`; },
      press(down) { c.style.scale = down ? '0.82' : '1'; },
    };
    new MutationObserver(raise).observe(document.body, {
      subtree: true, attributes: true, attributeFilter: ['open'],
    });
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', install);
  } else {
    install();
  }
})();
"""

PREVIEW_SETTLED = """
() => {
  const frame = document.getElementById('preview');
  return Boolean(frame && frame.srcdoc)
    && !frame.classList.contains('is-loading');
}
"""


# ---------- pacing ----------

class Hand:
    """The mouse, moved like a person moves it: eased, never teleporting."""

    def __init__(self, page):
        self.page = page
        self.x, self.y = REST
        self._show(self.x, self.y)

    def _show(self, x: float, y: float):
        self.page.mouse.move(x, y)
        self.page.evaluate("([x, y]) => window.filmCursor.move(x, y)", [x, y])

    def glide(self, x: float, y: float, ms: int = 520):
        steps = max(8, ms // 16)
        x0, y0 = self.x, self.y
        for i in range(1, steps + 1):
            t = i / steps
            ease = 0.5 - math.cos(math.pi * t) / 2
            self._show(x0 + (x - x0) * ease, y0 + (y - y0) * ease)
            self.page.wait_for_timeout(12)
        self.x, self.y = x, y

    def rest(self, ms: int = 700):
        self.glide(*REST, ms)

    def to(self, locator, ms: int = 520):
        locator.scroll_into_view_if_needed()
        box = locator.bounding_box()
        self.glide(box["x"] + box["width"] / 2,
                   box["y"] + box["height"] / 2, ms)

    def click(self, locator, ms: int = 520):
        self.to(locator, ms)
        self.page.wait_for_timeout(120)
        self.page.evaluate("window.filmCursor.press(true)")
        self.page.mouse.down()
        self.page.wait_for_timeout(70)
        self.page.mouse.up()
        self.page.evaluate("window.filmCursor.press(false)")

    def type_into(self, locator, text: str, replace: bool = True,
                  delay: int = KEY_DELAY, ms: int = 520):
        self.click(locator, ms)
        if replace:
            locator.press("ControlOrMeta+a")
            self.page.wait_for_timeout(200)
        locator.press_sequentially(text, delay=delay)


def pause(page, ms: int = BEAT):
    page.wait_for_timeout(ms)


def settle(page):
    """Wait for the preview to show the newest edit with its images."""
    page.wait_for_function(PREVIEW_SETTLED, timeout=15000)
    frame = page.frame_locator("#preview")
    frame.locator("body").wait_for()
    page.main_frame.child_frames[0].wait_for_function(
        "() => [...document.images].every((i) => i.complete)", timeout=15000)


def open_app(page, preset: str, text: str):
    """Boot, then load `preset` and wait until the preview shows `text`."""
    page.wait_for_function("() => typeof loadPreset === 'function' "
                           "&& htmail.doc !== null")
    page.evaluate("htmail.dirty = false")
    page.evaluate(f"loadPreset('{preset}')")
    page.wait_for_function(
        "(t) => document.getElementById('preview').srcdoc.includes(t)",
        arg=text)
    settle(page)


def preset_button(page, name: str):
    return page.locator("#preset-list .preset", has_text=name).first


# ---------- the films ----------

def presets(page, clock):
    open_app(page, "builtin:event-invite", "Example Meetup")
    hand = Hand(page)
    pause(page, 400)
    clock.mark_start()
    pause(page, SHORT)
    for name in ("Newsletter", "Product update"):
        hand.click(preset_button(page, name), ms=640)
        settle(page)
        pause(page, 700)
        if name == "Product update":
            clock.mark_poster()
        pause(page, LONG - 300)
    hand.click(preset_button(page, "Event invite"), ms=640)
    settle(page)
    hand.rest()
    pause(page, LONG)
    clock.mark_end()


def compose(page, clock):
    open_app(page, "builtin:event-invite", "Example Meetup")
    hand = Hand(page)
    pause(page, 400)
    clock.mark_start()
    pause(page, SHORT)
    hand.type_into(page.locator("#subject"),
                   "Join us: Example Meetup, 14 April")
    pause(page, SHORT)
    heading = page.locator(".zone[data-zone=header] .block input").first
    hand.type_into(heading, "Spring Meetup")
    settle(page)
    pause(page, SHORT)
    paragraph = page.locator(".zone[data-zone=body] .block textarea").nth(1)
    hand.click(paragraph)
    # The caret lands where the click did; put it after the last word.
    paragraph.evaluate("(el) => el.setSelectionRange(el.value.length, "
                       "el.value.length)")
    paragraph.press_sequentially(" Bring a friend.", delay=KEY_DELAY)
    settle(page)
    clock.mark_poster()
    pause(page, SHORT)
    rsvp = page.locator(".zone[data-zone=body] .block").nth(2)
    hand.click(rsvp.locator("button[title='Move up']"))
    settle(page)
    hand.rest()
    pause(page, LONG)
    clock.mark_end()


def preview(page, clock):
    open_app(page, "builtin:newsletter", "What shipped in March")
    hand = Hand(page)
    pause(page, 400)
    clock.mark_start()
    pause(page, SHORT)
    mobile = page.locator(".seg-btn[data-width='375']")
    desktop = page.locator(".seg-btn[data-width='640']")
    theme = page.locator("#theme-toggle")
    hand.click(mobile)
    pause(page, LONG)
    hand.click(desktop)
    pause(page, SHORT)
    hand.click(theme)            # auto -> light: pinned, looks the same
    pause(page, 350)
    hand.click(theme, ms=200)    # light -> dark
    clock.mark_poster()
    pause(page, LONG)
    hand.click(mobile)
    pause(page, LONG)
    hand.click(desktop)
    pause(page, SHORT)
    hand.click(theme)            # dark -> auto, back where it began
    hand.rest()
    pause(page, SHORT)
    clock.mark_end()


DEMO_ACCOUNT = {
    "label": "Demo", "host": "smtp.example.test", "port": 587,
    "security": "starttls", "user": "demo@example.test",
    "from_addr": "demo@example.test", "display_name": "Demo Sender",
    "password": "not-a-real-password",
}


def send(page, clock):
    open_app(page, "builtin:event-invite", "Example Meetup")
    # Off camera: an account to send from. Saving one opens no connection.
    page.evaluate("(a) => api('/api/accounts', {method: 'POST', "
                  "body: JSON.stringify(a)}).then(loadAccounts)",
                  DEMO_ACCOUNT)
    hand = Hand(page)
    pause(page, 400)
    clock.mark_start()
    pause(page, SHORT)
    hand.type_into(page.locator("#to"), "ada@example.test")
    pause(page, SHORT)
    hand.click(page.locator("#details-btn"))
    page.locator("#details-dialog[open]").wait_for()
    hand.glide(1150, 560, ms=700)
    clock.mark_poster()
    pause(page, 2600)
    hand.click(page.locator("#details-dialog button", has_text="Close"))
    pause(page, LONG)
    clock.mark_end()


def accounts(page, clock):
    open_app(page, "builtin:event-invite", "Example Meetup")
    hand = Hand(page)
    pause(page, 400)
    clock.mark_start()
    pause(page, SHORT)
    hand.click(page.locator("#accounts-open"))
    page.locator("#accounts-dialog[open]").wait_for()
    pause(page, SHORT)
    hand.to(page.locator("#acct-provider"))
    page.select_option("#acct-provider", "custom")
    pause(page, 300)
    fields = [("#acct-label", "Demo"), ("#acct-host", "smtp.example.test"),
              ("#acct-user", "demo@example.test"),
              ("#acct-password", "fake-password"),
              ("#acct-from", "demo@example.test")]
    for selector, value in fields:
        hand.type_into(page.locator(selector), value, delay=32, ms=380)
    pause(page, 400)
    hand.click(page.locator("#account-form button[type=submit]"))
    page.locator("#acct-status.is-good").wait_for()
    clock.mark_poster()
    pause(page, SHORT)  # "Account saved" stays up through the glide to Close
    hand.click(page.locator("#accounts-dialog .sheet-close button"))
    page.locator("#accounts-dialog[open]").wait_for(state="detached")
    hand.rest()
    pause(page, LONG)
    clock.mark_end()


def get_more(page, clock):
    open_app(page, "builtin:event-invite", "Example Meetup")
    hand = Hand(page)
    pause(page, 400)
    clock.mark_start()
    pause(page, SHORT)
    hand.click(page.locator("#feed-browse"))
    page.locator("#feed-list .feed-row", has_text="Black Friday").wait_for(
        timeout=20000)
    pause(page, LONG)
    hand.click(page.locator("#feed-install"))
    page.locator("#feed-status.is-good").wait_for(timeout=20000)
    pause(page, BEAT)
    hand.click(page.locator("#feed-dialog .sheet-close button"))
    pause(page, SHORT)
    hand.click(preset_button(page, "Black Friday"))
    page.wait_for_function(
        "() => document.getElementById('preview').srcdoc"
        ".includes('24 hours only')")
    settle(page)
    clock.mark_poster()
    hand.rest()
    pause(page, LONG + 300)
    clock.mark_end()


FLOWS = {
    "presets": presets,
    "compose": compose,
    "preview": preview,
    "send": send,
    "accounts": accounts,
    "get-more": get_more,
}
