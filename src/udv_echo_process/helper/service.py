"""Stateful helper operations shared by the local API and tests."""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from pathlib import Path

from udv_echo_process.helper.backend import (
    DECLARATION_ONLY_FIELDS,
    FINITE_CONTRACT_FIELDS,
    RUN_NAME_PATTERN,
    HelperBackend,
    HelperRefusal,
)
from udv_echo_process.helper.models import HelperSetup, PresetRecord
from udv_echo_process.helper.store import PresetStore


def _summary(record: PresetRecord) -> dict:
    return {
        "name": record.name,
        "version": record.version,
        "created_at": record.created_at,
    }


def _now() -> str:
    return (
        datetime.now(UTC)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


class HelperService:
    """Working setup, applied snapshot, preset store and serialized operations."""

    def __init__(
        self, *, store: PresetStore, backend: HelperBackend, data_dir: Path
    ) -> None:
        self.store = store
        self.backend = backend
        self.data_dir = Path(data_dir).expanduser().resolve()
        self.applied: HelperSetup | None = None
        self.applied_scope: str | None = None
        self.applied_read_back = False
        self._records: list[dict] = []
        self._run_lock = threading.Lock()
        self._running = False

    @property
    def records(self) -> list[dict]:
        return list(self._records)

    def state(self) -> dict:
        return {
            "ok": True,
            "backend": self.backend.status().model_dump(mode="json"),
            "presets": [_summary(record) for record in self.store.presets()],
            "applied": (
                self.applied.model_dump(mode="json")
                if self.applied is not None
                else None
            ),
            "applied_scope": self.applied_scope,
            "applied_instrument_read_back": self.applied_read_back,
            "records": self.records,
            "running": self._running,
        }

    def _set_applied(self, setup: HelperSetup, scope: str, read_back: bool) -> None:
        self.applied = setup
        self.applied_scope = scope
        self.applied_read_back = bool(read_back)

    def _clear_applied(self) -> None:
        self.applied = None
        self.applied_scope = None
        self.applied_read_back = False

    def _acquire_operation(self) -> None:
        if not self._run_lock.acquire(blocking=False):
            raise HelperRefusal(
                "run_in_progress", "Another helper instrument operation is in progress."
            )

    def _release_operation(self) -> None:
        self._running = False
        self._run_lock.release()

    def apply(self, payload: object) -> dict:
        if not isinstance(payload, dict) or "setup" not in payload:
            raise HelperRefusal("setup_missing", "Expected a JSON object with 'setup'.")
        setup = HelperSetup.model_validate(payload["setup"])
        status = self.backend.status()
        if status.configuration_apply_supported:
            self._acquire_operation()
            self._running = True
            try:
                result = self.backend.apply_configuration(setup)
            finally:
                self._release_operation()
            if not result.get("ok"):
                refused = {
                    "ok": False,
                    "outcome": "refused",
                    "reason": result.get("reason", "configuration_refused"),
                    "detail": result.get("detail", ""),
                    "scope": "provider",
                }
                for key in ("restore_error", "restoration_owed"):
                    if key in result:
                        refused[key] = result[key]
                if result.get("restore_error") or result.get("restoration_owed"):
                    self._clear_applied()
                return refused
            effective = HelperSetup.model_validate(result.get("setup", payload["setup"]))
            read_back = result.get("read_back") is True
            self._set_applied(effective, "provider", read_back)
            output = {
                "ok": True,
                "applied": effective.model_dump(mode="json"),
                "scope": "provider",
                "instrument_read_back": read_back,
                "finite_fields": list(FINITE_CONTRACT_FIELDS),
                "declaration_fields": list(DECLARATION_ONLY_FIELDS),
                "message": result.get("message")
                or (
                    "Applied through the explicit configuration provider; "
                    f"read_back={read_back}."
                ),
            }
            for key in ("changes", "facts", "read_back", "outcome"):
                if key in result:
                    output[key] = result[key]
            return output
        self._acquire_operation()
        self._running = True
        try:
            self._set_applied(setup, "helper_only", False)
        finally:
            self._release_operation()
        return {
            "ok": True,
            "applied": setup.model_dump(mode="json"),
            "scope": "helper_only",
            "instrument_read_back": False,
            "finite_fields": list(FINITE_CONTRACT_FIELDS),
            "declaration_fields": list(DECLARATION_ONLY_FIELDS),
            "message": (
                "Applied to helper state only. Instrument channel read/write is not "
                "wired in this slice; declaration-only fields are not sent to the provider."
            ),
        }

    def read_configuration(self, payload: object) -> dict:
        if not isinstance(payload, dict):
            raise HelperRefusal("read_payload_invalid", "Expected a JSON object.")
        self._acquire_operation()
        self._running = True
        try:
            result = self.backend.read_configuration()
        finally:
            self._release_operation()
        if not result.get("ok"):
            refused = {
                "ok": False,
                "outcome": "refused",
                "reason": result.get("reason", "configuration_read_refused"),
                "detail": result.get("detail", ""),
            }
            for key in ("restore_error", "restoration_owed"):
                if key in result:
                    refused[key] = result[key]
            return refused
        setup = HelperSetup.model_validate(result["setup"])
        read_back = result.get("read_back") is True
        if read_back:
            self._set_applied(setup, "read_back", True)
        else:
            self._clear_applied()
        return {
            "ok": True,
            "setup": setup.model_dump(mode="json"),
            "read_back": read_back,
            "facts": result.get("facts", []),
            "message": result.get("message")
            or (
                "Read current setup through the explicit configuration provider; "
                f"read_back={read_back}."
            ),
        }

    def save_preset(self, payload: object) -> dict:
        if not isinstance(payload, dict):
            raise HelperRefusal("preset_payload_invalid", "Expected a JSON object.")
        name = payload.get("name")
        if not isinstance(name, str):
            raise HelperRefusal("preset_name_invalid", "Preset name must be text.")
        if "setup" not in payload:
            raise HelperRefusal("setup_missing", "Expected a JSON object with 'setup'.")
        setup = HelperSetup.model_validate(payload["setup"])
        record = self.store.save(name, setup)
        return {
            "ok": True,
            "preset": _summary(record),
            "presets": [_summary(item) for item in self.store.presets()],
        }

    def load_preset(self, payload: object) -> dict:
        if not isinstance(payload, dict):
            raise HelperRefusal("preset_payload_invalid", "Expected a JSON object.")
        name = payload.get("name")
        if not isinstance(name, str) or not name:
            raise HelperRefusal("preset_name_invalid", "Preset name is required.")
        version = payload.get("version")
        if version is not None and (
            not isinstance(version, int) or isinstance(version, bool) or version < 1
        ):
            raise HelperRefusal("preset_version_invalid", "Version must be a positive integer.")
        record = self.store.load(name, version)
        return {
            "ok": True,
            "preset": _summary(record),
            "setup": record.setup.model_dump(mode="json"),
        }

    def run(self, payload: object) -> dict:
        if not isinstance(payload, dict) or "setup" not in payload:
            raise HelperRefusal("setup_missing", "Expected a JSON object with 'setup'.")
        name = payload.get("name")
        if not isinstance(name, str) or not RUN_NAME_PATTERN.fullmatch(name):
            raise HelperRefusal(
                "run_name_invalid",
                "Use a filename stem: letters/digits/underscore/hyphen, no path or extension.",
            )
        setup = HelperSetup.model_validate(payload["setup"])
        self._acquire_operation()
        self._running = True
        try:
            if self.applied is None or self.applied != setup:
                raise HelperRefusal(
                    "setup_not_applied",
                    "Review and apply the current setup before Run.",
                )
            result = self.backend.run(setup, name)
        finally:
            self._release_operation()
        if isinstance(result, dict) and result.get("ok"):
            record = {
                "name": name,
                "outcome": result.get("outcome"),
                "artifact": result.get("artifact"),
                "stored_at": _now(),
            }
            self._records.append(record)
            result["record"] = record
        return result
