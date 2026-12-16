# Local helper backend and UI wiring

The helper is a **localhost-only** companion over the ten-channel/multiplexer
configuration. This is the first wiring slice: the UI, durable presets and an
explicit seam to the existing finite acquisition command work; native channel
read/write, copy, duration normalization and exit/reset operations are **not**
implemented here (ALT-2/ALT-3/ALT-4 remain the contract). No live instrument
action has been exercised for this slice.

## Run

```bash
# configuration + preset editing only; runs are refused (no provider)
uv run udv-helper --data-dir outputs/helper --store-dir outputs/live/store

# enable the existing finite command through an explicit private provider
uv run udv-helper --provider private/provider.py --config private/config.json \
  --expect-mode instrument --data-dir outputs/helper --store-dir outputs/live/store
```

The server binds `127.0.0.1` only (default port 8765) and serves the static UI
at `/`. Presets and run definitions live under `--data-dir`; stored BDD files
live under `--store-dir`. No provider, native address table or credential is
bundled in the repository.

## What is wired

- **UI ↔ backend**: the served page loads `/api/state`, keeps presets on the
  backend (versioned on disk), loads a preset from the backend, submits Apply
  and Run through the JSON API, and displays the returned report. When no API
  responds (opened as a local file), the same page stays in its offline demo
  mode.
- **Presets**: `GET/POST /api/state`, `POST /api/presets/save`,
  `POST /api/presets/load`. The store (`presets.json`) refuses unknown format,
  corrupt records and blank names; versions only increase. Records contain no
  native pointer, process handle or credential.
- **Apply**: validates the setup and stores it as the helper's applied
  snapshot. It is explicitly **helper-only** (`scope: "helper_only"`,
  `instrument_read_back: false`); the response lists which fields the finite
  request carries and which remain operator declarations.
- **Run**: requires the applied snapshot to match and invokes
  `python -m udv_echo_process.cli acquire finite … --execute` as a child
  process with the configured provider/configuration. The public finite
  coordinator validates the stored BDD, restores through the provider and
  returns `stored_and_restored`; a refusal returns `ok: false` with a stable
  reason and never records a completed run. One run at a time.

### Finite mapping and refusals

Only participating channels are mapped to the public `FiniteChannel` request
(`channel, quantity, frequency_khz, profiles, gates, prf_us, emissions`). The
current public finite contract limits what this slice can carry:

- `repeats` must be `1` — otherwise `finite_contract_requires_single_sequence`;
- `first_channel` must be the lowest participating channel — otherwise
  `first_channel_not_supported_by_finite_slice` (the public workflow visits
  channels in ascending order);
- `block_entry` must be `profiles` — duration entry is refused as
  `duration_entry_not_supported` (no guessed conversion);
- helper fields `probe, first_gate_mm, resolution_mm, sound_speed_ms,
  burst_length, angle_deg` are **declaration-only** in this slice and are not
  applied by the finite path.

`Disable multiplexer` and `Clear & restart` are disabled in backend mode: their
backend operations are not wired and are not aliases for a Stop command.
There is no normal mux Stop-recording capability.

## API summary (JSON, same origin)

- `GET /api/state` → `{ok, backend:{configured,run_supported,mode,provider_present,config_present,store_directory,detail}, presets:[{name,version,created_at}], applied, records, running}`
- `POST /api/apply` body `{setup}` → `{ok, applied, scope:"helper_only", instrument_read_back:false, finite_fields, declaration_fields, message}`
- `POST /api/presets/save` body `{name, setup}` → `{ok, preset, presets}`
- `POST /api/presets/load` body `{name, version?}` → `{ok, preset, setup}`
- `POST /api/run` body `{name, setup}` → the finite report plus `{ok, outcome, artifact?, reason?, restoration_owed, record?}`; refused bodies return HTTP 400 with `{ok:false, error, detail?}`

## Verification (offline)

```bash
uv run --extra dev pytest tests/test_helper_models_store.py tests/test_helper_backend.py tests/test_helper_service_server.py
uv run --with playwright python tools/helper/verify_ui.py
```

The pytest files cover setup validation, durable preset versioning/corruption,
API round-trips, refusals, and one end-to-end provider seam using a fake
provider and the committed 1+2 BDD fixture. The browser script covers the
static offline page plus the served flow (state, save/load persisted on disk,
helper-only apply, stored fake-provider run, refusal, reload without browser
storage, no JS errors). All instrument-free.

## Limits

- No native channel parameter read/write, no copy implementation, no
  duration-to-profile normalization and no active exit/reset operations.
- The finite request carries only the seven fields above; the rest of the UI
  setup is a declaration and must not be described as applied.
- A completed provider run may only be accepted under the provider's own
  bounded scope; the helper adds no hardware authorization.
