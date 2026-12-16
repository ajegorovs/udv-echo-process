"""Loopback tests for the helper service and HTTP API."""

from __future__ import annotations

import argparse
import json
import threading
import urllib.error
import urllib.request

import pytest
from pydantic import ValidationError

from udv_echo_process.helper import (
    BackendStatus,
    HelperService,
    HelperSetup,
    PresetStore,
)
from udv_echo_process.helper.cli import build_service
from udv_echo_process.helper.server import create_server


def payload(participants=(1, 2, 3, 4), first=1, repeats=1, profiles=24):
    channels = []
    for index in range(1, 11):
        channels.append(
            {
                "channel": index,
                "probe": f"Channel {index}",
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
                "block_profiles": profiles,
                "block_duration_s": 1,
            }
        )
    return {
        "channels": channels,
        "mux": {
            "participants": list(participants),
            "first_channel": first,
            "repeats": repeats,
        },
        "notes": "",
    }


class StubBackend:
    def __init__(self, result=None):
        self.result = result or {
            "ok": True,
            "outcome": "stored_and_restored",
            "artifact": {"path": "stub.BDD", "sha256": "a" * 64, "streams": 2},
        }
        self.calls = []

    def status(self):
        return BackendStatus(
            configured=True,
            run_supported=True,
            mode="instrument",
            provider_present=True,
            config_present=True,
            store_directory="stub",
            detail="stub backend",
        )

    def run(self, setup, name):
        self.calls.append((setup, name))
        return dict(self.result)


def make_service(tmp_path, backend=None):
    data = tmp_path / "data"
    return HelperService(
        store=PresetStore(data),
        backend=backend or StubBackend(),
        data_dir=data,
    )


class Api:
    def __init__(self, server):
        host, port = server.server_address[:2]
        self.base = f"http://{host}:{port}"

    def get(self, path):
        return self._request("GET", path, None)

    def post(self, path, body):
        return self._request("POST", path, body)

    def _request(self, method, path, body):
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"} if data else {},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read().decode("utf-8"))


@pytest.fixture
def server(tmp_path):
    service = make_service(tmp_path)
    httpd = create_server(service, port=0, quiet=True)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield service, httpd, Api(httpd)
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def test_state_and_preset_save_load_round_trip(server, tmp_path):
    _service, _httpd, api = server
    status, state = api.get("/api/state")
    assert status == 200 and state["ok"] is True
    assert state["presets"] == []
    assert state["backend"]["detail"] == "stub backend"

    status, saved = api.post(
        "/api/presets/save", {"name": "four-sensor", "setup": payload()}
    )
    assert status == 200 and saved["ok"] is True
    assert saved["preset"]["version"] == 1
    assert (tmp_path / "data" / "presets.json").is_file()

    status, loaded = api.post(
        "/api/presets/load", {"name": "four-sensor", "version": 1}
    )
    assert status == 200
    assert loaded["setup"] == payload()
    assert loaded["preset"]["name"] == "four-sensor"

    status, missing = api.post("/api/presets/load", {"name": "absent"})
    assert status == 404 and missing["error"] == "preset_not_found"

    # A fresh store instance reads the same disk record.
    assert [p.version for p in PresetStore(tmp_path / "data").presets()] == [1]


def test_apply_is_explicitly_helper_only_and_validation_refuses_bad_setup(server):
    _service, _httpd, api = server
    status, applied = api.post("/api/apply", {"setup": payload()})
    assert status == 200 and applied["ok"] is True
    assert applied["scope"] == "helper_only"
    assert applied["instrument_read_back"] is False
    assert "profiles" in applied["finite_fields"]
    assert "angle_deg" in applied["declaration_fields"]

    bad = payload()
    bad["mux"]["first_channel"] = 9
    status, error = api.post("/api/apply", {"setup": bad})
    assert status == 400 and error["error"] == "validation_error"


def test_run_requires_apply_and_records_a_successful_backend_result(server):
    service, _httpd, api = server
    backend = StubBackend()
    service.backend = backend

    status, refused = api.post(
        "/api/run", {"name": "experiment-001", "setup": payload()}
    )
    assert status == 400 and refused["error"] == "setup_not_applied"

    assert api.post("/api/apply", {"setup": payload()})[0] == 200
    status, result = api.post(
        "/api/run", {"name": "experiment-001", "setup": payload()}
    )
    assert status == 200 and result["ok"] is True
    assert result["outcome"] == "stored_and_restored"
    assert result["record"]["artifact"]["path"] == "stub.BDD"
    assert backend.calls and backend.calls[0][1] == "experiment-001"
    state = api.get("/api/state")[1]
    assert state["records"][0]["name"] == "experiment-001"

    backend.result = {
        "ok": False,
        "outcome": "refused",
        "reason": "backend_not_configured",
        "restoration_owed": False,
    }
    status, refused = api.post(
        "/api/run", {"name": "experiment-001", "setup": payload()}
    )
    assert status == 200 and refused["ok"] is False
    assert refused["reason"] == "backend_not_configured"
    assert len(api.get("/api/state")[1]["records"]) == 1


def test_unconfigured_cli_service_serves_ui_and_refuses_run(tmp_path):
    args = argparse.Namespace(
        data_dir=tmp_path / "data",
        provider=None,
        config=None,
        store_dir=tmp_path / "store",
        expect_mode="instrument",
        observe_timeout_s=25.0,
        poll_s=0.2,
        attachment_window_s=4.0,
        run_timeout_s=180.0,
    )
    service = build_service(args)
    assert service.backend.status().configured is False
    httpd = create_server(service, port=0, quiet=True)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        api = Api(httpd)
        with urllib.request.urlopen(api.base + "/", timeout=30) as response:
            html = response.read().decode("utf-8")
        assert "UDV Control" in html
        assert "OFFLINE PROTOTYPE · REVISION 5" in html
        assert api.post("/api/apply", {"setup": payload()})[0] == 200
        status, result = api.post(
            "/api/run", {"name": "experiment-001", "setup": payload()}
        )
        assert status == 200 and result["ok"] is False
        assert result["reason"] == "backend_not_configured"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def test_helper_server_refuses_non_loopback_bind(tmp_path):
    service = make_service(tmp_path)
    with pytest.raises(ValueError, match="localhost-only"):
        create_server(service, host="0.0.0.0", port=0, quiet=True)


def test_helper_setup_equality_uses_typed_values():
    setup = HelperSetup.model_validate(payload())
    assert setup == HelperSetup.model_validate(payload())
    with pytest.raises(ValidationError):
        HelperSetup.model_validate(payload(participants=()))
