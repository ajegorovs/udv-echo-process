"""Local helper backend: versioned channel/mux presets and the finite-run seam.

The helper serves a small localhost UI over the ten-channel/multiplexer
configuration. This package owns validation, durable preset storage and the
explicit provider seam to the existing finite acquisition command; it does not
add native bindings and it performs no instrument action unless a provider was
explicitly configured and the operator starts a run.
"""

from __future__ import annotations

from udv_echo_process.helper.backend import (
    DECLARATION_ONLY_FIELDS,
    FINITE_CONTRACT_FIELDS,
    BackendStatus,
    FiniteProviderBackend,
    HelperRefusal,
    UnconfiguredBackend,
)
from udv_echo_process.helper.models import (
    PRESET_FORMAT,
    HelperChannel,
    HelperMux,
    HelperSetup,
    PresetRecord,
)
from udv_echo_process.helper.service import HelperService
from udv_echo_process.helper.store import PresetStore, PresetStoreError

__all__ = [
    "DECLARATION_ONLY_FIELDS",
    "FINITE_CONTRACT_FIELDS",
    "PRESET_FORMAT",
    "BackendStatus",
    "FiniteProviderBackend",
    "HelperChannel",
    "HelperMux",
    "HelperRefusal",
    "HelperService",
    "HelperSetup",
    "PresetRecord",
    "PresetStore",
    "PresetStoreError",
    "UnconfiguredBackend",
]
