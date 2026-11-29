import os
from contextlib import nullcontext

from .url_validation import URLResolutionError, validate_public_dns, validate_url

MAX_HTML_BYTES = 8 * 1024 * 1024
NAVIGATION_TIMEOUT_MS = 30000


class BrowserError(Exception):
    pass


def open_lightpanda_server():
    endpoint = os.environ.get("LIGHTPANDA_CDP_URL", "").strip()
    if endpoint:
        if not endpoint.startswith(("ws://127.0.0.1:", "ws://localhost:")):
            raise BrowserError("LIGHTPANDA_CDP_URL debe apuntar a un servidor local de Lightpanda.")
        return nullcontext(endpoint)

    try:
        from lightpanda import CDPServer
    except ImportError as error:
        raise BrowserError("Falta Lightpanda. Instala las dependencias con pip install -e '.[api]'.") from error

    return CDPServer()


def resolve_endpoint(server):
    return server if isinstance(server, str) else server.ws_endpoint


def fetch_html(url):
    validated_url = validate_url(url)
    try:
        validate_public_dns(validated_url)
    except URLResolutionError as error:
        raise BrowserError(str(error)) from error

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as error:
        raise BrowserError("Falta Playwright. Instala las dependencias con pip install -e '.[api]'.") from error

    try:
        with open_lightpanda_server() as server, sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(resolve_endpoint(server))
            try:
                context = browser.new_context()
                try:
                    page = context.new_page()
                    response = page.goto(
                        validated_url,
                        wait_until="domcontentloaded",
                        timeout=NAVIGATION_TIMEOUT_MS,
                    )
                    if response is not None and response.status >= 400:
                        raise BrowserError(f"Lightpanda recibió HTTP {response.status} al visitar {validated_url}.")
                    resolved_url = validate_url(page.url)
                    validate_public_dns(resolved_url)
                    html = page.evaluate("document.documentElement.outerHTML")
                finally:
                    context.close()
            finally:
                browser.close()
    except BrowserError:
        raise
    except (ValueError, URLResolutionError) as error:
        raise BrowserError(f"Lightpanda llegó a una dirección no permitida: {error}") from error
    except Exception as error:
        raise BrowserError(f"Lightpanda no pudo navegar la página: {error}") from error

    if not html.strip() or "<html" not in html.lower():
        raise BrowserError("Lightpanda no devolvió un documento HTML válido.")
    if len(html.encode("utf-8")) > MAX_HTML_BYTES:
        raise BrowserError("El HTML obtenido supera el límite de 8 MB.")
    return html, resolved_url
