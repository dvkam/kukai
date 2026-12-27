"""Open the device page in a browser and print its measurements, or serve it for other devices."""

import argparse
import functools
import json
import os
import platform
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import ConsoleMessage, sync_playwright

# The browser refuses every connection to another server, from the page and from its workers.
POLICY = (
    "default-src 'self'; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; "
    "style-src 'unsafe-inline'; img-src data:; form-action 'self'"
)


class PageHandler(SimpleHTTPRequestHandler):
    extensions_map = SimpleHTTPRequestHandler.extensions_map | {".js": "text/javascript", ".wasm": "application/wasm"}

    def end_headers(self) -> None:
        self.send_header("Content-Security-Policy", POLICY)
        super().end_headers()

    def log_message(self, format: str, *args: object) -> None:
        pass


def cpu_model() -> str:
    try:
        lines = Path("/proc/cpuinfo").read_text(encoding="utf8").splitlines()
    except OSError:
        return platform.processor()
    return next((line.partition(":")[2].strip() for line in lines if line.startswith("model name")), "")


def positive_int(value: str) -> int:
    if not value.isdecimal() or int(value) < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return int(value)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--setups", type=positive_int, default=1)
    parser.add_argument("--signatures", type=positive_int, default=1)
    parser.add_argument("--workers", type=positive_int, default=max(1, (os.cpu_count() or 2) - 1))
    parser.add_argument("--browser", choices=("chromium", "webkit"), default="chromium", help="webkit is Safari's engine")
    parser.add_argument("--serve", metavar="ADDRESS", help="only serve the page at this address, port 8125")
    args = parser.parse_args()

    handler = functools.partial(PageHandler, directory=args.package)
    server = ThreadingHTTPServer((args.serve or "127.0.0.1", 8125 if args.serve else 0), handler)
    if args.serve:
        print(f"Serving on port {server.server_port}. Stop with Ctrl+C.", file=sys.stderr)
        server.serve_forever()
    threading.Thread(target=server.serve_forever, daemon=True).start()

    origin = f"http://127.0.0.1:{server.server_port}/"
    foreign: list[str] = []
    load = os.getloadavg()
    with sync_playwright() as automation:
        if args.browser == "webkit":
            browser = automation.webkit.launch()
        else:
            browser = automation.chromium.launch(executable_path=os.environ.get("CHROME_BIN"))
        context = browser.new_context()
        context.on(
            "request",
            lambda request: None if request.url.startswith((origin, "data:")) else foreign.append(request.url),
        )
        page = context.new_page()

        def show(message: ConsoleMessage) -> None:
            print(message.text, file=sys.stderr, flush=True)
            if "Content Security Policy" in message.text:
                foreign.append(message.text)

        page.on("console", show)
        page.set_default_timeout(0)
        page.goto(origin)
        result = page.evaluate(
            """async (options) => {
                const { measure } = await import('./measure.js');
                return measure({ ...options, onProgress: (step) => console.log(step) });
            }""",
            {"setups": args.setups, "signatures": args.signatures, "workers": args.workers},
        )
        version = browser.version
        browser.close()
    server.shutdown()
    host = {"cpu_model": cpu_model(), "platform": platform.platform(), args.browser: version,
            "load_average_start": load, "load_average_end": os.getloadavg()}
    print(json.dumps({"host": host, **result}, indent=1, allow_nan=False))
    if foreign:
        print(f"The page tried to contact other servers: {foreign}", file=sys.stderr)
    return int(bool(foreign) or "error" in result)


if __name__ == "__main__":
    raise SystemExit(main())
