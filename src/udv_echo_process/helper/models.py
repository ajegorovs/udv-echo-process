"""Validated helper setup and preset models.

The wire shape matches the offline UI prototype (``udv-ui-prototype/v2``): ten
ordered channel configurations plus an independent mux recipe. These models are
the helper's current draft contract; full native read/write coverage and the
requested-versus-accepted block distinction remain open ALT-2/ALT-3 work.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, StrictInt, field_validator, model_validator

from udv_echo_process.models.base import ValueModel
from udv_echo_process.models.identity import SignalQuantity

PRESET_FORMAT = "udv-ui-prototype/v2"
PRESETS_FILE_FORMAT = "udv-helper-presets/v1"


class HelperChannel(ValueModel):
    """One channel configuration as edited in the helper prototype."""

    channel: int = Field(strict=True, ge=1, le=10)
    probe: str = Field(min_length=1, max_length=60)
    quantity: SignalQuantity
    frequency_khz: int = Field(strict=True, gt=0)
    prf_us: int = Field(strict=True, gt=0)
    emissions: int = Field(strict=True, gt=0)
    gates: int = Field(strict=True, gt=0)
    first_gate_mm: float = Field(ge=0, allow_inf_nan=False)
    resolution_mm: float = Field(gt=0, allow_inf_nan=False)
    sound_speed_ms: float = Field(gt=0, allow_inf_nan=False)
    burst_length: int = Field(strict=True, gt=0)
    angle_deg: float = Field(ge=0, le=180, allow_inf_nan=False)
    block_entry: Literal["profiles", "duration"]
    block_profiles: int = Field(strict=True, gt=0)
    block_duration_s: float = Field(gt=0, allow_inf_nan=False)

    @field_validator("probe")
    @classmethod
    def _probe_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Enter a channel label.")
        return value


class HelperMux(ValueModel):
    """Independent multiplexer recipe; four participants do not hide the rest."""

    participants: tuple[StrictInt, ...] = Field(min_length=1)
    first_channel: StrictInt = Field(ge=1, le=10)
    repeats: StrictInt = Field(ge=1)

    @field_validator("participants")
    @classmethod
    def _ordered_unique_in_range(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        if any(channel < 1 or channel > 10 for channel in value):
            raise ValueError("Every mux participant must be within 1..10.")
        if len(set(value)) != len(value) or list(value) != sorted(value):
            raise ValueError("Select unique mux participants in channel order.")
        return value

    @model_validator(mode="after")
    def _first_is_participant(self) -> HelperMux:
        if self.first_channel not in self.participants:
            raise ValueError("First channel must be a selected mux participant.")
        return self


class HelperSetup(ValueModel):
    """Ten reusable channel configurations plus the separate mux recipe."""

    channels: tuple[HelperChannel, ...] = Field(min_length=10, max_length=10)
    mux: HelperMux
    notes: str = Field(default="", max_length=4000)

    @model_validator(mode="after")
    def _channel_identities_in_order(self) -> HelperSetup:
        identities = tuple(channel.channel for channel in self.channels)
        if identities != tuple(range(1, 11)):
            raise ValueError("Channel identity must remain 1 through 10 in order.")
        return self


class PresetRecord(ValueModel):
    """One immutable saved preset version."""

    name: str = Field(min_length=1, max_length=80)
    version: int = Field(strict=True, ge=1)
    created_at: str
    setup: HelperSetup

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Preset name must not be blank.")
        return value
