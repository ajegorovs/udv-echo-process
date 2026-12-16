"""Offline tests for helper boundary mapping and the finite CLI seam."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from udv_echo_process.helper import (
    DECLARATION_ONLY_FIELDS,
    FINITE_CONTRACT_FIELDS,
    BackendStatus,
    FiniteProviderBackend,
    HelperRefusal,
    HelperSetup,
    PresetStore,
    UnconfiguredBackend,
)
from udv_echo_process.helper.backend import finite_definition
from udv_echo_process.helper.service import HelperService

ROOT = Path(__file__).resolve().parents[1]
BDD = ROOT / "data/automation-acceptance/finite-multiplex-20261029/mux-finite-01.BDD"


def payload(participants=(1, 2), first=1, repeats=1, profiles=5):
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


def test_finite_definition_maps_only_participants_and_declares_the_rest():
    setup = HelperSetup.model_validate(payload())
    definition = finite_definition(setup)
    assert definition["sequences"] == 1
    assert [c["channel"] for c in definition["channels"]] == [1, 2]
    assert definition["channels"][0]["profiles"] == 5
    assert set(definition["channels"][0]) == set(FINITE_CONTRACT_FIELDS)
    assert {"probe", "resolution_mm", "angle_deg"}.issubset(
        set(DECLARATION_ONLY_FIELDS)
    )


def test_finite_definition_refuses_repeats_visit_order_and_duration_entry():
    for changes, code in (
        ({"repeats": 2}, "finite_contract_requires_single_sequence"),
        ({"first": 2}, "first_channel_not_supported_by_finite_slice"),
    ):
        setup = HelperSetup.model_validate(
            payload(participants=(1, 2), **changes)
        )
        with pytest.raises(HelperRefusal) as exc:
            finite_definition(setup)
        assert exc.value.code == code

    raw = payload()
    raw["channels"][0]["block_entry"] = "duration"
    setup = HelperSetup.model_validate(raw)
    with pytest.raises(HelperRefusal) as exc:
        finite_definition(setup)
    assert exc.value.code == "duration_entry_not_supported"


def test_unconfigured_backend_reports_and_refuses(tmp_path):
    backend = UnconfiguredBackend(tmp_path)
    status = backend.status()
    assert isinstance(status, BackendStatus)
    assert status.configured is False and status.run_supported is False
    report = backend.run(HelperSetup.model_validate(payload()), "test")
    assert report["ok"] is False and report["reason"] == "backend_not_configured"


def test_configured_status_refuses_missing_paths_or_store(tmp_path):
    setup = HelperSetup.model_validate(payload())
    missing = FiniteProviderBackend(
        provider=tmp_path / "provider.py",
        config=tmp_path / "config.json",
        store_directory=tmp_path / "store",
        data_dir=tmp_path / "data",
    )
    assert missing.status().configured is False
    assert missing.run(setup, "test")["reason"] == "backend_not_configured"

    provider = tmp_path / "provider.py"
    provider.write_text(
        FAKE_PROVIDER.replace("__FIXTURE__", repr(BDD.as_posix())),
        encoding="utf-8",
    )
    config = tmp_path / "config.json"
    store = tmp_path / "store"
    provider.write_text("# placeholder\n", encoding="utf-8")
    config.write_text("{}\n", encoding="utf-8")
    store.mkdir()
    ready = FiniteProviderBackend(
        provider=provider, config=config, store_directory=store, data_dir=tmp_path / "data"
    )
    assert ready.status().configured is True
    assert ready.status().run_supported is True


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
        return request, receipt, {"native_calls": 0, "fixture": True}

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
    state = json.loads(config_path.read_text(encoding="utf-8"))
    setup = json.loads(Path(state["setup_file"]).read_text(encoding="utf-8"))
    return {"ok": True, "setup": setup, "read_back": True, "facts": ["fixture"]}


def helper_apply_configuration(*, config_path, setup):
    state = json.loads(config_path.read_text(encoding="utf-8"))
    Path(state["setup_file"]).write_text(json.dumps(setup), encoding="utf-8")
    return {
        "ok": True,
        "setup": setup,
        "read_back": True,
        "changes": [{"field": "fixture_applied"}],
    }
'''


def test_provider_seam_runs_the_real_finite_command_with_a_fake_provider(
    tmp_path,
):
    provider = tmp_path / "provider.py"
    provider.write_text(
        FAKE_PROVIDER.replace("__FIXTURE__", repr(BDD.as_posix())),
        encoding="utf-8",
    )
    config = tmp_path / "config.json"
    config.write_text("{}", encoding="utf-8")
    store = tmp_path / "store"
    store.mkdir()
    data = tmp_path / "data"
    backend = FiniteProviderBackend(
        provider=provider,
        config=config,
        store_directory=store,
        data_dir=data,
    )
    setup = HelperSetup.model_validate(payload())
    report = backend.run(setup, "helper-wire-test")
    assert report["ok"] is True, report
    assert report["outcome"] == "stored_and_restored"
    assert report["artifact"]["streams"] == 2
    assert report["artifact"]["sha256"]
    assert (store / "helper-wire-test.BDD").is_file()
    assert (data / "runs" / "helper-wire-test.definition.json").is_file()

    again = backend.run(setup, "helper-wire-test")
    assert again["ok"] is False
    assert again["reason"] == "run_name_definition_exists"


def test_configuration_provider_seam_reads_and_applies_through_the_explicit_provider(
    tmp_path,
):
    setup_file = tmp_path / "instrument-setup.json"
    setup_file.write_text(
        HelperSetup.model_validate(payload()).model_dump_json(), encoding="utf-8"
    )
    provider = tmp_path / "provider.py"
    provider.write_text(
        FAKE_PROVIDER.replace("__FIXTURE__", repr(BDD.as_posix())), encoding="utf-8"
    )
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"setup_file": str(setup_file)}), encoding="utf-8")
    store = tmp_path / "store"
    store.mkdir()
    backend = FiniteProviderBackend(
        provider=provider, config=config, store_directory=store, data_dir=tmp_path / "data"
    )
    status = backend.status()
    assert status.configuration_read_supported is True
    assert status.configuration_apply_supported is True

    service = HelperService(
        store=PresetStore(tmp_path / "data"),
        backend=backend,
        data_dir=tmp_path / "data",
    )
    read = service.read_configuration({})
    assert read["ok"] is True and read["read_back"] is True
    assert HelperSetup.model_validate(read["setup"]) == HelperSetup.model_validate(payload())
    assert service.applied == HelperSetup.model_validate(payload())

    changed = payload()
    changed["channels"][0]["probe"] = "Changed by provider"
    applied = service.apply({"setup": changed})
    assert applied["ok"] is True and applied["scope"] == "provider"
    assert applied["instrument_read_back"] is True
    assert service.applied.model_dump(mode="json") == changed
    saved = json.loads(setup_file.read_text(encoding="utf-8"))
    assert saved["channels"][0]["probe"] == "Changed by provider"


def test_provider_without_configuration_exports_keeps_apply_helper_only(tmp_path):
    provider = tmp_path / "provider.py"
    provider.write_text("def finite_preflight(*, request, config_path):\n    return {}\n", encoding="utf-8")
    config = tmp_path / "config.json"
    config.write_text("{}", encoding="utf-8")
    store = tmp_path / "store"
    store.mkdir()
    backend = FiniteProviderBackend(
        provider=provider, config=config, store_directory=store, data_dir=tmp_path / "data"
    )
    status = backend.status()
    assert status.configured is True
    assert status.configuration_read_supported is False
    assert status.configuration_apply_supported is False
    service = HelperService(
        store=PresetStore(tmp_path / "data"),
        backend=backend,
        data_dir=tmp_path / "data",
    )
    setup = payload()
    applied = service.apply({"setup": setup})
    assert applied["ok"] is True and applied["scope"] == "helper_only"
    read = service.read_configuration({})
    assert read["ok"] is False and read["reason"] == "configuration_provider_missing"


def test_run_name_is_validated_before_any_definition_path(tmp_path):
    backend = FiniteProviderBackend(
        provider=tmp_path / "provider.py",
        config=tmp_path / "config.json",
        store_directory=tmp_path / "store",
        data_dir=tmp_path / "data",
    )
    for bad in ("../escape", "a/b", "", ".-x", "has space"):
        report = backend.run(HelperSetup.model_validate(payload()), bad)
        assert report["ok"] is False and report["reason"] == "run_name_invalid"
    service = HelperService(
        store=PresetStore(tmp_path / "storedata"),
        backend=backend,
        data_dir=tmp_path / "storedata",
    )
    with pytest.raises(HelperRefusal) as exc:
        service.run({"name": "../escape", "setup": payload()})
    assert exc.value.code == "run_name_invalid"


def test_backend_paths_are_absolute_for_status_child_and_definitions(tmp_path, monkeypatch):
    (tmp_path / "store").mkdir()
    (tmp_path / "provider.py").write_text("# placeholder\n", encoding="utf-8")
    (tmp_path / "config.json").write_text("{}\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    backend = FiniteProviderBackend(
        provider=Path("provider.py"),
        config=Path("config.json"),
        store_directory=Path("store"),
        data_dir=Path("data"),
    )
    assert backend.provider == (tmp_path / "provider.py").resolve()
    assert backend.config == (tmp_path / "config.json").resolve()
    assert backend.store_directory == (tmp_path / "store").resolve()
    assert backend.data_dir == (tmp_path / "data").resolve()
    assert backend.status().configured is True


def test_provider_refusal_metadata_is_preserved_and_booleans_validated(tmp_path):
    setup_file = tmp_path / "setup.json"
    setup_file.write_text(json.dumps(payload()), encoding="utf-8")
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"setup_file": str(setup_file)}), encoding="utf-8")
    provider = tmp_path / "provider.py"
    provider.write_text(
        """def helper_read_configuration(*, config_path):
    return {"ok": False, "reason": "read_refused", "detail": "fixture",
            "restore_error": "keep this", "restoration_owed": True}

def helper_apply_configuration(*, config_path, setup):
    return {"ok": False, "reason": "apply_refused", "detail": "fixture",
            "restore_error": "restore failed", "restoration_owed": True}
""",
        encoding="utf-8",
    )
    store = tmp_path / "store"
    store.mkdir()
    backend = FiniteProviderBackend(
        provider=provider, config=config, store_directory=store, data_dir=tmp_path / "data"
    )
    read = backend.read_configuration()
    assert read["ok"] is False and read["restore_error"] == "keep this"
    assert read["restoration_owed"] is True
    applied = backend.apply_configuration(HelperSetup.model_validate(payload()))
    assert applied["ok"] is False
    assert applied["restore_error"] == "restore failed"
    assert applied["restoration_owed"] is True

    setup_json = json.dumps(payload())
    provider.write_text(
        "import json\n"
        "def helper_read_configuration(*, config_path):\n"
        "    return {'ok': True, 'setup': json.loads(" + repr(setup_json) + "), 'read_back': 'false'}\n",
        encoding="utf-8",
    )
    bad_read = backend.read_configuration()
    assert bad_read["ok"] is False
    assert bad_read["reason"] == "configuration_provider_invalid_result"
