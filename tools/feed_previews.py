"""Screenshots of feed presets, for the preview images on the website.

Each preset is rendered by htmail's own renderer from the exact bytes being
published, then photographed in headless Chromium with scripts off and every
network request refused. So a preview shows the email as a mail client shows
it before remote images load, and making one fetches nothing: a preset's
image URLs are third-party servers that have no business seeing the build.
"""
WIDTH = 640           # CSS px. Email layouts are built around 600.
SCALE = 2             # so the image stays sharp on high-density screens
# A full-page shot is never shorter than the window, so a tall window padded
# a short email with empty canvas. Start short and let the page set the height.
START_HEIGHT = 100
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class PreviewError(RuntimeError):
    pass


def screenshots(pages: dict[str, str]) -> dict[str, bytes]:
    """One full-height PNG per {id: html}."""
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise PreviewError(
            "previews need Playwright: pip install -e '.[e2e]' and then "
            "playwright install chromium") from exc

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
            context.route("**/*", lambda route: route.abort())
            for slug, html in pages.items():
                page = context.new_page()
                page.set_content(html, wait_until="load")
                shots[slug] = page.screenshot(full_page=True, type="png")
                page.close()
        finally:
            browser.close()
    return shots


def png_size(png: bytes) -> tuple[int, int]:
    """(width, height) from the PNG header."""
    if png[:8] != PNG_SIGNATURE or png[12:16] != b"IHDR":
        raise PreviewError("the screenshot is not a PNG")
    return int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")
