"""Durable, versioned helper preset storage on disk."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from udv_echo_process.helper.models import (
    PRESETS_FILE_FORMAT,
    HelperSetup,
    PresetRecord,
)


class PresetStoreError(ValueError):
    """A preset operation was refused with a stable reason code."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        self.code = code
        self.detail = detail or code
        super().__init__(self.detail)


class PresetStore:
    """A single JSON file holding immutable preset versions.

    Every save reads the file, appends a higher version for that name and
    atomically replaces the file. Corrupt, unknown-format or invalid records
    are refused rather than silently reset. No native pointer, credential or
    machine binding is stored here.
    """

    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)
        self.path = self.directory / "presets.json"
        self._lock = threading.RLock()

    def _read(self) -> list[PresetRecord]:
        if not self.path.exists():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise PresetStoreError(
                "preset_store_unreadable", f"Preset store is unreadable: {exc}"
            ) from exc
        if not isinstance(raw, dict) or raw.get("format") != PRESETS_FILE_FORMAT:
            raise PresetStoreError(
                "preset_store_unknown_format",
                "Preset store has an unknown or missing format.",
            )
        entries = raw.get("presets")
        if not isinstance(entries, list):
            raise PresetStoreError("preset_store_invalid", "Preset list is missing.")
        records: list[PresetRecord] = []
        try:
            for entry in entries:
                records.append(PresetRecord.model_validate(entry))
        except ValidationError as exc:
            raise PresetStoreError(
                "preset_store_invalid", f"Preset store contains an invalid record: {exc}"
            ) from exc
        return records

    def _write(self, records: list[PresetRecord]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        payload = {
            "format": PRESETS_FILE_FORMAT,
            "presets": [record.model_dump(mode="json") for record in records],
        }
        text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        handle, temp_name = tempfile.mkstemp(
            prefix=".presets-", suffix=".tmp", dir=self.directory
        )
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
            os.replace(temp_name, self.path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)

    def presets(self) -> list[PresetRecord]:
        """Every saved version, in name/version order."""
        with self._lock:
            return sorted(
                self._read(), key=lambda record: (record.name, record.version)
            )

    def save(self, name: str, setup: HelperSetup) -> PresetRecord:
        """Append a new immutable version for ``name`` and persist it."""
        if not isinstance(name, str) or not name.strip() or len(name) > 80:
            raise PresetStoreError(
                "preset_name_invalid", "Preset name must be 1-80 characters."
            )
        with self._lock:
            records = self._read()
            versions = [r.version for r in records if r.name == name]
            version = max(versions) + 1 if versions else 1
            record = PresetRecord(
                name=name,
                version=version,
                created_at=datetime.now(UTC)
                .isoformat(timespec="seconds")
                .replace("+00:00", "Z"),
                setup=setup,
            )
            self._write([*records, record])
            return record

    def load(self, name: str, version: int | None = None) -> PresetRecord:
        """Load one version, or the newest version when ``version`` is None."""
        with self._lock:
            matches = [r for r in self._read() if r.name == name]
            if version is not None:
                matches = [r for r in matches if r.version == version]
            if not matches:
                raise PresetStoreError("preset_not_found", f"No preset named {name!r}.")
            return max(matches, key=lambda record: record.version)
