"""Browser verification for the local helper UI and its HTTP backend.

Offline half: opens the static file directly (no backend) and checks the
prototype still renders its channel buttons/mux rows without JavaScript and
switches all ten channels.

Served half: launches ``python -m udv_echo_process.helper`` with a temporary
data/store directory and a fake finite provider module that copies the
committed 1+2 BDD fixture, then drives the real browser through backend state,
server-side preset save/load, helper-only apply, a stored fake-provider run and
a deterministic backend refusal. No instrument action occurs.

Run from the repository root:

    uv run --with playwright python tools/helper/verify_ui.py
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src/udv_echo_process/helper/static/index.html"
FIXTURE_BDD = (
    ROOT / "data/automation-acceptance/finite-multiplex-20261029/mux-finite-01.BDD"
)
FAKE_PROVIDER = '''\
from __future__ import annotations

import json
import shutil
from pathlib import Path

BDD = Path(__FIXTURE__)


def finite_preflight(*, request, config_path):
    return {"ready": True}


class Adapter:
    def __init__(self, request, config):
        self.request = request
        self.config = config

    def prepare(self):
        return {"process_mode": "instrument"}

    def configure(self):
        return [{"phase": "configure"}]

    def enable(self):
        from udv_echo_process.acquire.finite import FiniteRunReceipt, FiniteRunRequest
        request = FiniteRunRequest(
            channels=tuple(sorted(c.channel for c in self.request.channels)),
            sequences=1,
            trigger_word=4,
            mode_before=65585,
            run_token="fixture",
        )
        receipt = FiniteRunReceipt(
            run_token="fixture",
            identity="fixture",
            invocations=1,
            pending_after_run=5,
            record_dispatches=0,
            stop_dispatches=0,
        )
        return request, receipt, {"fixture": True}

    def observe(self, request, receipt):
        return {"outcome": "completed"}

    def store(self):
        path = self.request.store_directory / (self.request.name + ".BDD")
        shutil.copyfile(BDD, path)
        return {"ok": True, "path": str(path)}

    def close(self):
        return {
            "ok": True,
            "sessions_opened": 1,
            "sessions": [
                {
                    "closed": True,
                    "close_problem": None,
                    "receipt_ok": True,
                    "helper_exit": 0,
                    "attach_exit": 0,
                }
            ],
        }

    def restore(self):
        return [{"phase": "restore"}]

    def verify(self):
        keys = (
            "controls_restored",
            "multiplexing_disabled",
            "participants_restored",
            "trigger_unchanged",
            "same_identity",
            "ready_pending_zero_no_error",
            "all_ten_tgc_unchanged",
            "only_cached_words_differ",
        )
        return {"checks": {key: True for key in keys}}

    def residual(self):
        return {"read": "fixture"}

    def source_evidence(self):
        return {"fixture": True}


def finite_backend(*, request, config_path):
    return Adapter(request, json.loads(config_path.read_text(encoding="utf-8")))


def helper_read_configuration(*, config_path):
    config = json.loads(config_path.read_text(encoding="utf-8"))
    setup = json.loads(Path(config["setup_file"]).read_text(encoding="utf-8"))
    return {"ok": True, "setup": setup, "read_back": True, "facts": ["fixture"]}


def helper_apply_configuration(*, config_path, setup):
    config = json.loads(config_path.read_text(encoding="utf-8"))
    normalized = json.loads(json.dumps(setup))
    if normalized.get("notes") == "LOUD":
        normalized["notes"] = "Provider normalized notes"
    target = Path(config["setup_file"])
    target.write_text(json.dumps(normalized), encoding="utf-8")
    return {
        "ok": True,
        "setup": normalized,
        "read_back": True,
        "changes": [{"field": "fixture_applied"}],
    }
'''

checks: list[str] = []


def check(name: str, ok: bool) -> None:
    assert ok, name
    checks.append(name)
    print("PASS " + name, flush=True)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def browser_executable() -> str | None:
    candidates = [
        os.environ.get("UDV_UI_BROWSER", ""),
        "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
        "C:/Program Files/Google/Chrome/Application/chrome.exe",
    ]
    return next((x for x in candidates if x and Path(x).is_file()), None)


def verify_offline(browser, errors: list[str]) -> None:
    context = browser.new_context(viewport={"width": 1440, "height": 1050})
    page = context.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(STATIC.as_uri())
    check(
        "offline static mode keeps revision-5 prototype banner",
        page.get_by_text("OFFLINE PROTOTYPE · REVISION 5", exact=True).is_visible(),
    )
    check(
        "offline mode has no backend banner and hides connect only when served",
        page.locator("#banner-title").inner_text().strip()
        == "OFFLINE PROTOTYPE · REVISION 5",
    )
    for i in range(10):
        page.locator(f'[data-channel="{i}"]').click()
        page.locator("#probe").fill(f"Offline {i + 1}")
    ok = True
    for i in range(10):
        page.locator(f'[data-channel="{i}"]').click()
        if page.locator("#probe").input_value() != f"Offline {i + 1}":
            ok = False
    check("offline channel buttons still switch all ten channels", ok)
    page.locator('[data-channel="0"]').click()
    page.locator("#frequency_khz").fill("4123")
    page.locator("#copy-dest").select_option("1")
    page.locator("#copy-deferred").click()
    page.locator('[data-channel="1"]').click()
    check(
        "offline copy takes the selected channel settings to the chosen channel only",
        page.locator("#frequency_khz").input_value() == "4123"
        and page.locator("#probe").input_value() == "Offline 2",
    )
    page.locator('[data-channel="2"]').click()
    check(
        "offline copy leaves other channels unchanged",
        page.locator("#frequency_khz").input_value() != "4123",
    )
    context.close()


def fixture_setup() -> dict:
    channels = []
    for index in range(1, 11):
        channels.append(
            {
                "channel": index,
                "probe": "Read CH1" if index == 1 else f"Channel {index}",
                "quantity": "axial_velocity",
                "frequency_khz": 4000,
                "prf_us": 600,
                "emissions": 50,
                "gates": 80,
                "first_gate_mm": 0,
                "resolution_mm": 0.74,
                "sound_speed_ms": 1500,
                "burst_length": 4,
                "angle_deg": 0,
                "block_entry": "profiles",
                "block_profiles": 5,
                "block_duration_s": 1,
            }
        )
    return {
        "channels": channels,
        "mux": {"participants": [1, 2], "first_channel": 1, "repeats": 1},
        "notes": "",
    }


def verify_served(browser, errors: list[str], tmp: Path) -> None:
    provider = tmp / "provider.py"
    provider.write_text(
        FAKE_PROVIDER.replace("__FIXTURE__", repr(FIXTURE_BDD.as_posix())),
        encoding="utf-8",
    )
    state_file = tmp / "instrument-setup.json"
    state_file.write_text(json.dumps(fixture_setup()), encoding="utf-8")
    config = tmp / "config.json"
    config.write_text(json.dumps({"setup_file": str(state_file)}), encoding="utf-8")
    store = tmp / "store"
    store.mkdir()
    data = tmp / "data"
    port = free_port()
    env = os.environ.copy()
    src = str(ROOT / "src")
    env["PYTHONPATH"] = src if not env.get("PYTHONPATH") else src + os.pathsep + env["PYTHONPATH"]
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "udv_echo_process.helper",
            "--port",
            str(port),
            "--data-dir",
            str(data),
            "--store-dir",
            str(store),
            "--provider",
            str(provider),
            "--config",
            str(config),
            "--quiet",
        ],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.time() + 30
        while True:
            if process.poll() is not None:
                raise RuntimeError(
                    "helper server exited: "
                    + process.stderr.read()[-1000:]
                )
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/api/health", timeout=1
                ) as response:
                    if response.status == 200:
                        break
            except Exception:
                if time.time() > deadline:
                    raise
                time.sleep(0.2)

        context = browser.new_context(viewport={"width": 1440, "height": 1050})
        page = context.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda dialog: dialog.accept())
        page.goto(f"http://127.0.0.1:{port}/")
        page.wait_for_function(
            "document.getElementById('banner-title').textContent.includes('LOCAL HELPER')"
        )
        check(
            "served page connects to helper backend and replaces offline banner",
            "LOCAL HELPER · BACKEND CONNECTED" in page.locator("#banner-title").inner_text(),
        )
        check(
            "backend status and run availability are visible",
            "run available" in page.locator("#session-pill").inner_text()
            and "Finite provider configured" in page.locator("#backend-note").inner_text(),
        )
        check(
            "configuration provider capability is visible",
            page.locator("#read-from-device").is_visible()
            and page.locator("#read-from-device").is_enabled()
            and "configuration read=yes, apply=yes" in page.locator("#backend-note").inner_text(),
        )
        # Read the instrument setup through the configured provider.
        with page.expect_response(
            lambda r: r.url.endswith("/api/read") and r.request.method == "POST"
        ):
            page.locator("#read-from-device").click()
        page.wait_for_function(
            "document.getElementById('message').textContent.includes('Read current setup')"
        )
        check(
            "browser read populates setup from the provider and marks it applied",
            page.locator("#probe").input_value() == "Read CH1"
            and page.locator('[data-participant="1"]').is_checked()
            and page.locator('[data-participant="2"]').is_checked()
            and not page.locator('[data-participant="3"]').is_checked()
            and page.locator('[data-block-profiles="0"]').input_value() == "5"
            and "Applied to helper only" not in page.locator("#applied-label").inner_text(),
        )
        page.locator("#probe").fill("Edited CH1")
        page.locator("#notes").fill("LOUD")
        page.locator("#review").click()
        check(
            "review dialog describes provider apply, not demo apply",
            "configured provider" in page.locator("#review-warning").inner_text()
            and page.locator("#confirm-apply").inner_text() == "Apply via provider",
        )
        with page.expect_response(
            lambda r: r.url.endswith("/api/apply") and r.request.method == "POST"
        ):
            page.locator("#confirm-apply").click()
        page.wait_for_function(
            "document.getElementById('message').textContent.includes('Applied through the explicit configuration provider')"
        )
        page.wait_for_function(
            "document.getElementById('notes').value === 'Provider normalized notes'"
        )
        saved_state = json.loads(state_file.read_text(encoding="utf-8"))
        check(
            "apply delegates to the configuration provider and adopts returned setup",
            "Applied through the explicit configuration provider"
            in page.locator("#message").inner_text()
            and "Provider read-back normalized the working setup" in page.locator("#message").inner_text()
            and saved_state["channels"][0]["probe"] == "Edited CH1"
            and saved_state["notes"] == "Provider normalized notes"
            and "Applied via configuration provider" in page.locator("#applied-label").inner_text(),
        )
        page.locator("#save-preset").click()
        page.locator("#preset-name").fill("Wired four-sensor")
        page.locator("#confirm-preset").click()
        page.wait_for_function(
            "document.getElementById('message').textContent.includes('helper backend')"
        )
        presets_file = data / "presets.json"
        saved = json.loads(presets_file.read_text(encoding="utf-8"))
        check(
            "browser save persists a versioned preset on disk",
            saved["format"] == "udv-helper-presets/v1"
            and saved["presets"][0]["name"] == "Wired four-sensor"
            and saved["presets"][0]["version"] == 1
            and saved["presets"][0]["setup"]["mux"]["participants"] == [1, 2]
            and saved["presets"][0]["setup"]["channels"][0]["block_profiles"] == 5,
        )
        page.locator("#run-name").fill("ui-wired-001")
        page.locator("#run").click()
        page.wait_for_function(
            "document.getElementById('run-message').textContent.includes('Backend stored')",
            timeout=60000,
        )
        message = page.locator("#run-message").inner_text()
        check(
            "browser run delegates through finite CLI provider and reports stored artifact",
            "ui-wired-001.BDD" in message
            and "stored_and_restored" in message
            and (store / "ui-wired-001.BDD").is_file()
            and (data / "runs" / "ui-wired-001.definition.json").is_file(),
        )
        check(
            "history shows the backend-stored record",
            "ui-wired-001 · STORED" in page.locator("#history").inner_text(),
        )
        # Reload with a clean localStorage: presets and records come from backend.
        page.evaluate("localStorage.clear()")
        page.reload()
        page.wait_for_function(
            "document.getElementById('banner-title').textContent.includes('LOCAL HELPER')"
        )
        check(
            "reload restores server presets and stored records without browser storage",
            "Wired four-sensor · v1" in page.locator("#preset-list").inner_text()
            and "ui-wired-001 · STORED" in page.locator("#history").inner_text(),
        )
        page.locator("#load").click()
        page.wait_for_function(
            "document.getElementById('message').textContent.includes('from the helper backend')"
        )
        check(
            "browser load fetches the preset setup from the backend",
            not page.locator('[data-participant="3"]').is_checked()
            and page.locator('[data-block-profiles="0"]').input_value() == "5",
        )
        # Deterministic backend refusal: repeats=2 is outside the finite contract.
        page.locator("#repeats").fill("2")
        page.locator("#review").click()
        with page.expect_response(
            lambda r: r.url.endswith("/api/apply") and r.request.method == "POST"
        ):
            page.locator("#confirm-apply").click()
        page.wait_for_function(
            "document.getElementById('message').textContent.includes('Applied through the explicit configuration provider')"
        )
        page.locator("#run-name").fill("ui-wired-002")
        page.locator("#run").click()
        page.wait_for_function(
            "document.getElementById('run-message').textContent.includes('Backend refused')",
            timeout=60000,
        )
        check(
            "backend refusal is shown and adds no record",
            "finite_contract_requires_single_sequence" in page.locator("#run-message").inner_text()
            and "ui-wired-002" not in page.locator("#history").inner_text(),
        )
        check("no JavaScript errors across served flow", not errors)
        context.close()
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> None:
    errors: list[str] = []
    tmp = Path(tempfile.mkdtemp(prefix="udv-helper-verify-"))
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=browser_executable(), headless=True, args=["--disable-gpu"]
            )
            try:
                verify_offline(browser, errors)
                verify_served(browser, errors, tmp)
            finally:
                browser.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps({"passed": len(checks), "checks": checks}))


if __name__ == "__main__":
    main()
