"""Offline tests for helper setup validation and durable preset storage."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest
from pydantic import ValidationError

from udv_echo_process.helper import (
    HelperSetup,
    PresetStore,
    PresetStoreError,
)


def setup_payload() -> dict:
    channels = []
    for index in range(1, 11):
        channels.append(
            {
                "channel": index,
                "probe": f"Channel {index}",
                "quantity": "echo_amplitude" if index == 1 else "axial_velocity",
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
                "block_profiles": 24,
                "block_duration_s": 1,
            }
        )
    return {
        "channels": channels,
        "mux": {"participants": [1, 2, 3, 4], "first_channel": 1, "repeats": 1},
        "notes": "",
    }


def test_setup_accepts_ten_channels_mixed_quantities_and_mux_recipe():
    setup = HelperSetup.model_validate(setup_payload())
    assert len(setup.channels) == 10
    assert setup.channels[0].quantity.value == "echo_amplitude"
    assert setup.channels[1].quantity.value == "axial_velocity"
    assert setup.mux.participants == (1, 2, 3, 4)


def test_setup_rejects_out_of_order_identity_and_bad_mux():
    payload = setup_payload()
    payload["channels"][3]["channel"] = 5
    with pytest.raises(ValidationError):
        HelperSetup.model_validate(payload)

    payload = setup_payload()
    payload["mux"]["participants"] = [2, 1]
    with pytest.raises(ValidationError):
        HelperSetup.model_validate(payload)

    payload = setup_payload()
    payload["mux"]["first_channel"] = 9
    with pytest.raises(ValidationError, match="First channel must be"):
        HelperSetup.model_validate(payload)

    payload = setup_payload()
    payload["channels"][0]["frequency_khz"] = "4000"
    with pytest.raises(ValidationError):
        HelperSetup.model_validate(payload)

    payload = setup_payload()
    payload["channels"][0]["probe"] = "   "
    with pytest.raises(ValidationError):
        HelperSetup.model_validate(payload)


def test_presets_round_trip_across_a_fresh_process_view_and_version():
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        first = PresetStore(directory)
        setup = HelperSetup.model_validate(setup_payload())
        v1 = first.save("four-sensor", setup)
        v2 = first.save("four-sensor", setup)
        assert (v1.version, v2.version) == (1, 2)
        assert v1.created_at.endswith("Z")

        reopened = PresetStore(directory)
        assert [p.version for p in reopened.presets()] == [1, 2]
        loaded = reopened.load("four-sensor")
        assert loaded.version == 2
        assert loaded.setup == setup
        assert reopened.load("four-sensor", 1).version == 1
        raw = json.loads((directory / "presets.json").read_text(encoding="utf-8"))
        assert raw["format"] == "udv-helper-presets/v1"
        assert "setup" in raw["presets"][0]
        # No native pointer/credential fields are serialized.
        assert set(raw["presets"][0]["setup"]) == {"channels", "mux", "notes"}


def test_store_refuses_missing_unknown_and_corrupt_records(tmp_path):
    store = PresetStore(tmp_path)
    with pytest.raises(PresetStoreError) as exc:
        store.load("absent")
    assert exc.value.code == "preset_not_found"

    (tmp_path / "presets.json").write_text(
        json.dumps({"format": "other/v9", "presets": []}), encoding="utf-8"
    )
    with pytest.raises(PresetStoreError) as exc:
        store.presets()
    assert exc.value.code == "preset_store_unknown_format"

    (tmp_path / "presets.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(PresetStoreError) as exc:
        store.presets()
    assert exc.value.code == "preset_store_unreadable"

    (tmp_path / "presets.json").write_bytes(b"\xff\xfe\x00")
    with pytest.raises(PresetStoreError) as exc:
        store.presets()
    assert exc.value.code == "preset_store_unreadable"

    (tmp_path / "presets.json").write_text(
        json.dumps({"format": "udv-helper-presets/v1", "presets": [{"name": "x"}]}),
        encoding="utf-8",
    )
    with pytest.raises(PresetStoreError) as exc:
        store.presets()
    assert exc.value.code == "preset_store_invalid"



def test_concurrent_saves_for_one_name_never_lose_a_version(tmp_path):
    import threading

    store = PresetStore(tmp_path)
    setup = HelperSetup.model_validate(setup_payload())
    barrier = threading.Barrier(4)
    versions: list[int] = []
    errors: list[BaseException] = []

    def save():
        try:
            barrier.wait(timeout=10)
            versions.append(store.save("shared", setup).version)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=save) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert not errors
    assert sorted(versions) == [1, 2, 3, 4]
    assert [p.version for p in store.presets()] == [1, 2, 3, 4]
