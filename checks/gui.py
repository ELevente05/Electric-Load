"""Chromium end-to-end checks for the real HTTP app without physical hardware."""
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pc"))
from app import Handler, ThreadingHTTPServer, serve
from station import Station


def run(folder):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.station = Station(Path(folder))
    thread = threading.Thread(target=serve, args=(server,), daemon=True)
    thread.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
            page = browser.new_page(viewport={"width": 1366, "height": 900})
            page.set_default_timeout(4500)
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            assert page.is_disabled("#start")
            page.click("#connect")
            page.wait_for_selector("#ports option:has-text('No serial')", state="attached")
            assert page.is_disabled("#open")
            page.click("#cancel")
            page.click("#demo")
            page.wait_for_selector("#state:text('idle')")
            page.fill("#duration_s", "1")
            page.click("#arm")
            page.click("#start")
            page.wait_for_selector("#notice:text('Time cutoff')")
            with page.expect_download() as downloaded:
                page.click("#download")
            lines = downloaded.value.path().read_text().splitlines()
            assert len(lines) == 12 and 'Time cutoff' in lines[-1]
            page.select_option("#mode", "CV")
            page.fill("#target_v", "2.8")
            page.click("#arm")
            page.wait_for_selector("#error:text('CV target')")
            page.select_option("#mode", "Profile")
            page.fill("#duration_s", "60")
            page.set_input_files("#upload", str(Path(__file__).resolve().parents[1]/"pc/example.xlsx"))
            page.wait_for_selector("#preview:text('15.0 s')")
            page.click("#arm")
            page.wait_for_selector("#chartName:text('Profile preview')")
            page.click("#start")
            page.wait_for_selector("#state:text('running')")
            page.wait_for_selector("#value-current_a:text('4.000')")
            if os.environ.get("SHOT"):
                page.screenshot(path=os.environ["SHOT"], full_page=True)
            page.click("#stop")
            page.wait_for_selector("#notice:text('Operator stop')")
            page.click('[data-view="log"]')
            assert page.locator("#samples tr").count() > 10
            page.click('[data-view="sensors"]')
            assert page.locator("#analog tr").count() == 9
            page.click('[data-view="bench"]')
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.click("#demo")
            page.wait_for_selector("#state:text('offline')")
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        thread.join()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, patch("app.ports", return_value=[]):
        run(tmp)
    print("GUI flow passed")
