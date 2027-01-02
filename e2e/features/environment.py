import functools
import http.server
import pathlib
import threading

from playwright.sync_api import sync_playwright

FRONTEND_DIR = pathlib.Path(__file__).parent.parent.parent / "frontend"
PORT = 8765


def before_all(context):
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler,
        directory=str(FRONTEND_DIR),
    )
    context.httpd = http.server.HTTPServer(("localhost", PORT), handler)
    t = threading.Thread(target=context.httpd.serve_forever)
    t.daemon = True
    t.start()

    context.playwright = sync_playwright().start()
    context.browser = context.playwright.chromium.launch()
    context.base_url = f"http://localhost:{PORT}"


def before_scenario(context, scenario):
    context.page = context.browser.new_page()


def after_scenario(context, scenario):
    if scenario.status == "failed":
        reports = pathlib.Path(__file__).parent.parent / "reports"
        reports.mkdir(exist_ok=True)
        safe = scenario.name.replace(" ", "_").replace("/", "_")
        context.page.screenshot(path=str(reports / f"{safe}.png"))
    context.page.close()


def after_all(context):
    context.browser.close()
    context.playwright.stop()
    context.httpd.shutdown()
