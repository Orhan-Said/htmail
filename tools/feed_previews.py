"""Screenshots of feed presets, for the preview images on the website.

Each preset is rendered by htmail's own renderer from the exact bytes being
published, then photographed in headless Chromium with scripts off and the
network shut. The feed's own pictures are handed over from disk when the page
asks for their exact address. Every other request is refused, so making a
preview fetches nothing: any other image URL is a third-party server that has
no business seeing the build, and its picture shows as it does in a mail
client before remote images load.
"""
from png_file import SIGNATURE

WIDTH = 640           # CSS px. Email layouts are built around 600.
SCALE = 2             # so the image stays sharp on high-density screens
# A full-page shot is never shorter than the window, so a tall window padded
# a short email with empty canvas. Start short and let the page set the height.
START_HEIGHT = 100


# The pictures that were handed over and still do not show.
UNSEEN = """(handed) => [...document.images]
    .filter((image) => handed.includes(image.src) && !image.naturalWidth)
    .map((image) => image.src)"""


class PreviewError(RuntimeError):
    pass


def screenshots(pages: dict[str, str],
                pictures: dict[str, bytes]) -> dict[str, bytes]:
    """One full-height PNG per {id: html}. `pictures` is {url: PNG bytes},
    the only addresses that get an answer."""
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise PreviewError(
            "previews need Playwright: pip install -e '.[e2e]' and then "
            "playwright install chromium") from exc

    def answer(route):
        body = pictures.get(route.request.url)
        if body is None:
            route.abort()
        else:
            route.fulfill(body=body, content_type="image/png")

    shots = {}
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Error as exc:
            raise PreviewError(
                f"could not start Chromium ({exc}); run: playwright install "
                "chromium") from exc
        try:
            context = browser.new_context(
                viewport={"width": WIDTH, "height": START_HEIGHT},
                device_scale_factor=SCALE, java_script_enabled=False,
                color_scheme="light")
            context.route("**/*", answer)
            for slug, html in pages.items():
                page = context.new_page()
                page.set_content(html, wait_until="load")
                unseen = page.evaluate(UNSEEN, list(pictures))
                if unseen:
                    raise PreviewError(f"{slug}: the browser cannot show "
                                       + ", ".join(unseen))
                shots[slug] = page.screenshot(full_page=True, type="png")
                page.close()
        finally:
            browser.close()
    return shots


def png_size(png: bytes) -> tuple[int, int]:
    """(width, height) from the PNG header."""
    if png[:8] != SIGNATURE or png[12:16] != b"IHDR":
        raise PreviewError("the screenshot is not a PNG")
    return int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")
