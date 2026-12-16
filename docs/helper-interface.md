# Local helper backend and UI wiring

The helper is a **localhost-only** companion over the ten-channel/multiplexer
configuration. This is the first wiring slice: the UI, durable presets and an
explicit seam to the existing finite acquisition command work; the helper
itself does not implement native channel read/write, copy, duration
normalization or exit/reset operations (ALT-2/ALT-3/ALT-4 remain the
contract). Live instrument actions are claimed only where the live-verification
section below records them.

## Run

```bash
# configuration + preset editing only; runs are refused (no provider)
uv run udv-helper --data-dir outputs/helper --store-dir outputs/live/store

# enable the existing finite command through an explicit private provider
uv run udv-helper --provider private/provider.py --config private/config.json \
  --expect-mode instrument --data-dir outputs/helper --store-dir outputs/live/store
```

The server binds `127.0.0.1` only (default port 8765) and serves the static UI
at `/`. Every request must carry a loopback `Host`; every POST must be
`Content-Type: application/json`, and when a browser sends `Origin` it must
match the loopback helper origin. These checks reject cross-site simple POSTs
and DNS-rebinding hosts before JSON is parsed. Presets and run definitions live under `--data-dir`; stored BDD files
live under `--store-dir`. No provider, native address table or credential is
bundled in the repository.

## What is wired

- **UI ↔ backend**: the served page loads `/api/state`, keeps presets on the
  backend (versioned on disk), loads a preset from the backend, submits Apply
  and Run through the JSON API, and displays the returned report. When no API
  responds (opened as a local file), the same page stays in its offline demo
  mode.
- **Helper-state copy**: the channel editor's Copy parameters control copies the
  selected channel's editable helper settings into one chosen destination
  channel (keeping the destination's probe label) and marks the setup as a
  working change. This is not a native UDOP copy: the complete native parameter
  image and separate TGC block are not copied by the helper.
- **Presets**: `GET /api/state`, `POST /api/presets/save`,
  `POST /api/presets/load`. The store (`presets.json`) refuses unknown format,
  corrupt records and blank names; versions only increase. Records contain no
  native pointer, process handle or credential.
- **Apply**: validates the setup and stores it as the helper's applied
  snapshot. It is explicitly **helper-only** (`scope: "helper_only"`,
  `instrument_read_back: false`); the response lists which fields the finite
  request carries and which remain operator declarations.
- **Channel configuration read/apply (provider-owned)**: when the trusted
  provider module also exports `helper_read_configuration` and/or
  `helper_apply_configuration`, `/api/read` and `/api/apply` delegate to it.
  The provider owns native ordering, admission and read-back; the helper
  validates the returned setup and never writes native state itself. Provider
  `read_back`/`instrument_read_back` values must be JSON booleans; a read
  without `read_back: true` does not leave an applied snapshot, and Apply
  adopts the provider's returned effective setup as the working setup. Without
  those exports, Apply stays explicitly helper-only and Read is refused
  (`configuration_provider_missing`). The provider is inspected statically
  (AST top-level functions) for status flags `configuration_read_supported`
  and `configuration_apply_supported`.
- **Run**: requires the applied snapshot to match and invokes
  `python -m udv_echo_process.cli acquire finite … --execute` as a child
  process with the configured provider/configuration. The public finite
  coordinator validates the stored BDD, restores through the provider and
  returns `stored_and_restored`; a refusal returns `ok: false` with a stable
  reason and never records a completed run. One configuration operation or run
  at a time (serialized lock).

### Optional configuration provider exports

```python
def helper_read_configuration(*, config_path) -> dict:
    # -> {"ok": True, "setup": <HelperSetup dict>, "read_back": True, "facts": [...]}
    # or {"ok": False, "reason": "...", "detail": "..."}

def helper_apply_configuration(*, config_path, setup) -> dict:
    # -> {"ok": True, "setup": <effective HelperSetup dict>, "read_back": True,
    #     "changes": [...], "message": "..."}
    # or {"ok": False, "reason": "...", "detail": "..."}
```

The provider must be passed explicitly with `--provider`/`--config`. The
repository has no configuration provider implementation; the fake provider in
tests only proves the wiring. The field inventory and open gaps are in
[`helper-field-matrix.md`](dop3000/helper-field-matrix.md).

### Finite mapping and refusals

Only participating channels are mapped to the public `FiniteChannel` request
(`channel, quantity, frequency_khz, profiles, gates, prf_us, emissions`). The
current public finite contract limits what this slice can carry:

- `repeats` must be `1` — otherwise `finite_contract_requires_single_sequence`;
- `first_channel` must be the lowest participating channel — otherwise
  `first_channel_not_supported_by_finite_slice` (the public workflow visits
  channels in ascending order);
- `block_entry` must be `profiles` for the finite command request — duration
  entry is refused as `duration_entry_not_supported` (no guessed conversion);
  the machine-local provider's configuration apply accepts whole-second
  duration requests and returns the accepted profile count plus a
  `duration_normalized` fact;
- helper fields `probe, first_gate_mm, resolution_mm, sound_speed_ms,
  burst_length, angle_deg` are **declaration-only** in this slice and are not
  applied by the finite path.

`Disable multiplexer` and `Clear & restart` are disabled in backend mode: their
backend operations are not wired and are not aliases for a Stop command.
There is no normal mux Stop-recording capability.

## API summary (JSON, same origin)

- `GET /api/state` → `{ok, backend:{configured,run_supported,mode,provider_present,config_present,store_directory,detail,configuration_read_supported,configuration_apply_supported}, presets:[{name,version,created_at}], applied, applied_scope:"helper_only"|"provider"|"read_back"|null, applied_instrument_read_back, records, running}`
- `POST /api/read` body `{}` → `{ok, setup, read_back, facts, message}` or `{ok:false, outcome:"refused", reason, detail}` (provider-owned; marks the applied snapshot when `read_back` is true)
- `POST /api/apply` body `{setup}` → provider mode: `{ok, applied, scope:"provider", instrument_read_back, changes?, facts?, message}` or `{ok:false, outcome:"refused", reason, detail}`; without a configuration provider: `{ok, applied, scope:"helper_only", instrument_read_back:false, finite_fields, declaration_fields, message}`
- `POST /api/presets/save` body `{name, setup}` → `{ok, preset, presets}`
- `POST /api/presets/load` body `{name, version?}` → `{ok, preset, setup}`
- `POST /api/run` body `{name, setup}` → the finite report plus `{ok, outcome, artifact?, reason?, restoration_owed, record?}`
- Malformed bodies/validation/unknown-run-name errors return HTTP 400 with `{ok:false, error, detail?}`; `application/json` is required on POSTs (HTTP 415 otherwise) and loopback Host/same-origin matching is enforced (HTTP 403 otherwise). Provider/run refusals are HTTP 200 with `{ok:false, outcome:"refused", reason, detail?, restoration_owed?, restore_error?}`. A provider apply refusal with restoration debt clears the applied snapshot until a fresh read or apply.

## Verification (offline)

```bash
uv run --extra dev pytest tests/test_helper_models_store.py tests/test_helper_backend.py tests/test_helper_service_server.py
uv run --with playwright python tools/helper/verify_ui.py
```

The pytest files cover setup validation, durable preset versioning/corruption,
API round-trips, refusals, configuration-provider read/apply wiring and one
end-to-end provider seam using a fake provider and the committed 1+2 BDD
fixture. The browser script covers the static offline page plus the served flow
(state, backend status flags, provider read populating the setup, provider
apply writing the fake instrument state, helper-state channel copy, save/load
persisted on disk, stored fake-provider run, refusal, reload without browser
storage, no JS errors). A provider-normalized effective setup is adopted by
the UI; 18 browser checks pass. All instrument-free.

## Limits

- No native channel parameter read/write implementation in this repository, no
  copy implementation, no duration-to-profile normalization inside the helper
  itself and no active exit/reset operations. Configuration read/apply only
  exist as the provider-owned seam above. A machine-local development provider (not shipped)
  exercised live read and a bounded manual-channel column-field apply with
  exact native-snapshot restore, plus disabled-mode mux recipe writes for
  participants/repeats/first channel, per-channel block profile count, and
  dialog-only first-gate, sound-speed and burst-length fields with snapshot
  read-back and per-run restore, while live TGC tables are read as per-channel
  digest facts and dialog-write recomputation is reported, while one live
  finite trial was executed and stored through a separate private patched
  provider (the general provider's finite preflight still refuses until the
  reference and automatic Store-dialog workflow are wired into helper Run); see
  [`dop3000/helper-field-matrix.md`](dop3000/helper-field-matrix.md#live-verification--2026-12-16-private-provider-not-in-this-repository).
- The finite request carries only the seven fields above; the rest of the UI
  setup is a declaration and must not be described as applied.
- A completed provider run may only be accepted under the provider's own
  bounded scope; the helper adds no hardware authorization.
