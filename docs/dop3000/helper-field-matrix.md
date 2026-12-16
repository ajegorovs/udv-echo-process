# Helper field inventory and capability matrix

ALT-2 scope: the experiment-required settings the helper must persist and
exchange with a provider, with their units, evidence, dependencies and known
blockers. This is a **contract and inventory**, not a claim that every field is
currently readable or writable through the helper.

Evidence classes:
- **manual** — DOP3000-3010 manual chapters in `manual-reference/`;
- **crop** — committed UI captions, with the `UI-*` id from
  [`ui-element-index.md`](ui-element-index.md);
- **mechanism** — source/behavior findings recorded in
  [`multiplexer-control-notes.md`](multiplexer-control-notes.md) (these are
  mostly private-source-grounded, not fresh live reads);
- **helper** — what the public helper backend implements in this repository.

## 1. Channel configuration fields

| Field | Unit / domain | Helper role | Evidence (read) | Evidence (write / dependency) | Status in helper slice |
|---|---|---|---|---|---|
| Channel identity | 1..10 integer | one of ten ordered channels | crop `UI-MENU-10`, `UI-SIDEBAR-01`; mechanism: `Current_Channel` word 83 cached; selected-channel handler saves outgoing channel | selected-channel routing can persist outgoing image; choosing a channel is not a harmless read | **validated schema only**; native read/write not wired |
| Operator label / probe | text ≤60 | operator declaration | none — not a native parameter | none | **declaration-only**; not sent to provider |
| Quantity / compute | `axial_velocity` or `echo_amplitude` | per-channel compute type | manual §11 (per-channel data type); crop `UI-MENU-10` mentions Compute; BDD reader exposes quantity | app-owned Compute selection; mixed quantities allowed, no same-quantity rule | **validated schema**; mapped into finite request |
| US frequency | kHz, integer >0 | key acoustic field | crop `UI-OVERLAY-05` / `UI-WINDOW-01`; BDD `source_freq_khz` | via Operating parameters dialog; measured ladder/assisted-mode hazards apply | **mapped into finite request**; native read/write not wired |
| PRF period | µs, integer >0 | acoustic timing | crop `UI-OVERLAY-05`, `UI-SIDEBAR-01` (600 vs 500 pixel trap); BDD `pulse_repetition_freq_hz` | via dialog; coupled with velocity scale | **mapped into finite request** |
| Emissions per profile | integer >0 | timing/signal quality | crop `UI-OVERLAY-05`; BDD word 14 | via dialog; assisted channels recompute | **mapped into finite request** |
| Number of gates | integer >0 | depth sampling | crop `UI-OVERLAY-05`; BDD `n_gates` | write **Resolution before Nb of gates** when auto-resolution is on (`acquire/config.py`) | **mapped into finite request** |
| Resolution | mm >0 | depth step (ladder rung) | crop `UI-OVERLAY-05`; BDD `resolution_mm`; ladder rule `c/12000` | snapping/clamping; dependency with gates/burst | **declaration-only in finite request**; schema holds value |
| First gate depth | mm ≥0 | gate origin | crop `UI-OVERLAY-05`; BDD `gate1_mm` | via dialog; paired with gate count/resolution | **declaration-only in finite request** |
| Burst length | combo integer | sampling volume / pulse | crop `UI-OVERLAY-05`, `UI-OVERLAY-24`; BDD `burst_length` | selecting burst can re-select sampling volume and raise modal warning | **declaration-only in finite request** |
| Sound speed | m/s >0 | physics constant | crop `UI-OVERLAY-05`; BDD `sound_speed_ms` | via Operating parameters dialog; read timeout/empty-first-open hazard exists | **declaration-only in finite request** |
| Doppler angle | degrees 0..180 | geometry | crop `UI-OVERLAY-05`; BDD `doppler_angle_deg` | via dialog | **declaration-only in finite request** |
| Sampling volume | mm (combo/derived) | derived display | crop `UI-OVERLAY-05`; BDD `sampling_volume_mm` (index conversion not reviewed) | derived from burst/other values; no reviewed conversion for the effective thickness | **not in helper schema** (gap) |
| Sensitivity | combo (`low`/`medium`/`high`-like) | receiver | crop `UI-OVERLAY-05`; BDD `sensitivity` | via dialog; per-channel image | **not in helper schema** (gap) |
| Emitting power | combo | transmit power | crop `UI-OVERLAY-05`; BDD `emit_power` | TGC Auto coupling: changing emitting power can rewrite TGC mode/amplification with a warning (`B11` in `acquisition-ui-model.md`) | **not in helper schema** (gap) |
| TGC | mode + start/end dB + **separate 2048-byte table per channel** | depth compensation | crop `UI-OVERLAY-05` shows `Tgc [dB]`; mechanism notes separate array | native copy handler copies TGC block; `Write_Para_Fct_And_Tgc`; TGC mode coupling `B02/B11` | **not in helper schema** (gap; blocker for full recall) |
| Number of skipped profiles | integer ≥0 | acquisition | crop `UI-OVERLAY-05`; BDD word 84 | dialog checkbox `Apply skip profile` | **not in helper schema** (gap) |
| Velocity scale factor | derived float | readout | crop `UI-OVERLAY-05`; BDD `velo_max_ms` | derived from PRF/angle/sound speed | **not in helper schema** (derived; do not write) |
| Probe connector / coupling flags | booleans | hardware flags | crop `UI-OVERLAY-05` (`No emission on Probe In/Out`, `Use US coupling parameters`) | dialog checkboxes | **not in helper schema** (gap) |
| Assisted mode | per-image boolean (word 1) | hidden mode | mechanism notes: images store 1 for channels 4–9, 0 for 1–3,10 | loading an assisted channel can trigger assisted recomputation and refresh write-back; avoid in first live slice | **not in helper schema** (hazard documented) |
| TGC Auto | mode 2 observed | hidden mode | mechanism notes: owner accepted retained channel-10 Auto | coupled with assisted/emitting power | **not in helper schema** (hazard documented) |

## 2. Multiplexer recipe and block sizing

| Field | Unit / domain | Helper role | Evidence | Dependency / gap |
|---|---|---|---|---|
| Participants | non-empty ordered unique subset of 1..10 | mux participants | crop `UI-MENU-10`; manual §11.2; mechanism bits per channel | changing participation can route/load parameters; validate and read back |
| First channel | 1..10, must be participant | start channel | crop `UI-MENU-10`; manual §11; mechanism: `Mpx_Mode` bits 16–19 (`ItemIndex+1`) | finite slice currently supports only lowest participant; full traversal order not measured |
| Sequence repeats | integer ≥1 | sequence count | crop `UI-MENU-10`; manual §11.2; mechanism cached word 53 vs live `Mpx_Nb_Sequences` | finite contract currently limits `sequences` to 1; live/global count must be read, cached word is not live truth |
| Per-channel block request | profiles count **or** duration seconds | requested desired setting | crop `UI-MENU-10` (`Acquire [n] Profiles or during [s] seconds`) | duration entry updates profile count to closest achievable (owner CH2: 1 s → 24 profiles / 0.96 s); no public conversion law |
| Per-channel block accepted | accepted profile count + normalized duration fact | **must be distinct from request** | owner report; manual 100 ms minimum per channel recommendation | live provider returns accepted profiles and a `duration_normalized` fact; schema still carries one requested block shape; **partial** |
| Finite / roll-over flag | boolean control (polarity control-specific) | finite-stop vs roll-over | crop `UI-MENU-10` (`Roll over the channels`); mechanism: bit 0 set = finite-stop | roll-over not selected in first milestone; preserve as-is if not changing |
| External trigger | word / mode | preserve only | crop `UI-OVERLAY-11`; mechanism trigger word 4 measured | preserve, do not modify in helper scope |
| Enable multiplexer | command/state | explicit operator action | manual §11.2; mechanism native handler starts acquisition path | no normal mux Stop; Disable mux and Clear & restart are separate actions; not wired in helper backend mode |
| Channel copy | source→destination; `To current channel` / `To all used channels` | deferred feature | crop `UI-MENU-10`; manual note; mechanism copy handler copies TGC and calls parameter reader/writer | must copy complete parameter image + separate TGC per destination; **deferred** in helper UI/backend |

## 3. Requested vs accepted separation (required contract rule)

A block is one device-normalized definition with **two entry routes**; the
helper must retain both facts independently:

```text
requested: {mode: "profiles", profiles: 24}
           or {mode: "duration", duration_s: 1.0}
accepted:  {profiles: 24, duration_s: 0.96, source: "udp_read_back"}
           or null when no device read-back has happened
```

The current helper slice stores only a requested-shaped block
(`block_entry`, `block_profiles`, `block_duration_s`) and uses
`block_profiles` for the finite request. Splitting these into explicit
requested/accepted fields (with `source`) is the next ALT-2 schema change; the
owner's CH2 example is an observation, never a general conversion.

## 4. Schema boundaries

The helper setup already separates:

- **Channel configurations** — ten ordered channel entries;
- **Mux recipe** — participants, first channel, repeats (independent of the
  editor's selected channel);
- **Working edits / saved preset versions** — immutable versions on disk,
  distinct from working setup and applied snapshot;
- **Run results** — backend records with artifact identity (kept outside the
  preset);
- **Live binding** — not stored in presets; a provider/config path is supplied
  explicitly when starting the helper.

Still open (explicit blockers before a complete recall/apply contract):

1. **Required-field coverage**: sensitivity, emitting power, TGC table/mode,
   sampling volume, skipped profiles, probe/coupling flags, assisted/TGC-Auto
   state (matrix rows marked *not in helper schema*).
2. **Complete native image and TGC exchange**: the provider contract must
   carry per-channel 256-word parameter images and 2048-byte TGC tables, with
   enumerated allowed cache differences; the public helper currently models
   only visible UI fields.
3. **Requested/accepted block split** and UDOP-normalized duration read-back.
4. **Provider configuration export**: `helper_read_configuration` /
   `helper_apply_configuration` are wired in the helper backend and UI but no
   provider implementation exists in the repository; a provider must own safe
   native ordering, admission and read-back.
5. **Copy semantics** (complete parameter image + TGC, destination identity,
   unrelated channels) and **Disable/Clear & restart** effects remain
   unimplemented and must be qualified separately.

## Live verification — 2026-12-16 (private provider, not in this repository)

A private development provider (machine-local, not committed) exercised the
helper seam against a running DOP instrument with no sensors attached:

- **Read-only snapshot**: identity checked against the observed process; all ten
  native channel images and the multiplexer words decoded without mutation.
  Participants came from the `Mpx_Mode` participant bits (observed
  `{1, 2, 10}`), first channel from bits 16–19 (`1`), repeats from
  `Mpx_Nb_Sequences` (`5`), block from `Mpx_Nb_Profiles`/`Mpx_Nb_Seconds`
  (`5` profiles / `0` s).
- **Field decoding used**: quantity from op word 31 (`0` velocity, `1` echo),
  resolution from the acquisition-rate gate-step decode, first gate from the
  gate-depth equation, and the remaining scalar fields straight from
  `_OP_PARAM` (frequency, PRF, gates, emissions, sound speed, burst length,
  angle). The helper schema's `probe` label and `block_duration_s` in profile
  mode are declared placeholders; TGC is still not read.
- **Bounded apply**: six parameter-column fields are writable
  (`frequency_khz`, `prf_us`, `emissions`, `gates`, `resolution_mm`,
  `angle_deg`; resolution before gates) on manual channels by routing through
  the application's own channel selection and restoring the baseline display
  channel afterwards. Live UI tests changed channel 1 emissions `8→9` and
  channel 2 emissions `50→51`, verified each through a fresh native snapshot,
  then restored them; raw images and all words returned identical to baseline
  with the current channel back at 1.
- **Mux recipe apply (live-verified)**: the disabled-mode native actor writes
  participants (observed `{1,2,10}→{1,2}→{1,2,10}`), sequence repeats
  (`5→6→5`) and first channel (`1→2→1`) with fresh native snapshot read-back
  and current channel restored to 1. Each restore matched the pre-apply
  snapshot (`word_diffs_after_restore = {}`, `raw_word_diffs_after_restore =
  {}`). Toggling participants can update display-cache words inside channel
  images (observed channel-10 words 53/83/93) relative to an older snapshot;
  those cache words are not mapped configuration fields. The provider refuses
  active multiplexing (`Mpx_Mode` bit 1) and single-channel mux targets.
- **Accepted block count**: helper read maps each channel's stored
  profiles-per-block from its native image word 51 (observed 5 for channels
  1–2, 100 for 3–9, 1 for 10).
- **Block profile apply (live-verified)**: the native value-button actor writes
  `Btn_Mpx_Nb_Profiles` for the routed channel. Channel 1 changed `5→6→5` with
  word 51 and the global cache matching (`6`, then restored), raw images and
  all words identical after restore.
- **Duration entry (live-verified with normalization)**: native storage keeps
  only the accepted profile count (image word 51); the seconds value is an
  input control cache, not a stored parameter. A provider apply requested
  `block_entry: "duration", block_duration_s: 1.0` on channel 1: the native
  `Btn_Mpx_Nb_Seconds` write made the application accept `66` profiles
  (`5→66`); the returned effective setup reported `block_entry: "profiles",
  block_profiles: 66` plus fact `duration_normalized` (`requested_seconds: 1.0`,
  `baseline_profiles: 5`, `accepted_profiles: 66`, `stored_form: profiles`).
  Baseline restore (`block_profiles: 5`) returned exact raw images/words/TGC.
  Fractional or sub-second duration requests are refused
  (`live_duration_requires_whole_seconds`) because this slice's native value
  control is only measured with whole seconds ≥ 1. The schema still carries
  one requested block shape rather than separate requested/accepted fields;
  the normalized fact records the accepted count.
- **Dialog text fields (live-verified)**: sound speed and first-gate depth are
  written through the app's own `Operating parameters` dialog, accepted, and
  re-read on a reopened dialog. Channel 1 sound speed `1480→1481→1480` returned
  exact raw/setup state, with resolution derived `1.85→1.85125→1.85` and first
  gate derived `13.246→13.25495→13.246` and restored. First gate request `14`
  was accepted as `13.986` (dialog text `14`); restoring text `13.246` returned
  exact word 9/raw baseline. The dialog's own integer display for this row is
  not the accepted value — the read-back is the authority.
- **Burst length (live-verified)**: the public dialog transaction wrote channel
  1 burst `10→12→10` (`state: verified`); sampling volume re-selected
  `1.850→2.220→1.850`; helper setup, all native words and raw images matched
  baseline after restore. No sampling-volume value is stored in the helper
  schema; the dialog read-back is reported as evidence.
- **TGC tables (read + recompute observed)**: the live provider now reads all
  ten per-channel 2048-byte TGC tables at their slot and returns SHA-256
  digests as read facts. A dialog first-gate write on channel 1 recomputed
  that channel's TGC table (`tgc_recomputed: [1]`, digest
  `fceb7d5...→b38cd1...` while changed); restoring first gate to `13.246`
  returned the original digest and exact raw images/words. The provider
  records `tgc_recomputed`/`tgc_unchanged` facts rather than silently hiding
  the coupling. TGC is still **not in the helper schema** and has no write or
  native-copy path in this slice.
- **Quantity switch attempt (not enabled)**: the legacy menu-host route to
  `Compute > Echo` on the current channel opened a painted warning:
  `Warning` / `The default parameters will be selected` with
  `For all channels` checked (and `Only for the current channel` as the
  alternative), buttons `Cancel` / `Accept`. It was answered at its safe
  (`Cancel`) end. Channel image word 31 did not change on any channel, and raw
  images, TGC digests and words matched the pre-attempt baseline after the
  guard was dismissed. Accept would replace parameter images with defaults
  (all channels by default), so quantity writes remain refused.
- **Live finite trial executed through a private patched provider**: a
  machine-local copy of the measured phase engine was re-referenced to the
  current baseline (CH1 temporarily gates 80; control mode `73776` masked with
  the derived bit, participants `[1,2,10]`, 5 repeats, trigger 4) and run
  through `udv-acquire finite --execute`. Configure removed CH10, set count 1
  and set the finite flag; the native Run armed the finite sequence; the first
  fresh observation showed `strip_view: store`, `Current_Channel: 2`,
  `Mpx_Mode: 2162739`, `pending: 0`. The application then opened its `Store`
  dialog automatically; the engine's store phase refused on that overlay
  (`Refusal: overlay_present`) because its host StoreDialogCommit does not
  write the working-directory field. The held block was completed through the
  public Store-dialog workflow (`assert_working_directory`, `set_store_name`,
  `commit_store`, `wait_for_stored_file`) with name `helper-live-finite-01`:
  - `helper-live-finite-01.BDD` — 32,616 bytes, SHA-256
    `c43c2145d7148133112284f6e9fd466d72b0a209daeaf3492d184d2a4f72ef3f`;
    decoded `AcquisitionMode.SEQUENTIAL`, 2 streams, channels 1 and 2,
    `axial_velocity`, `mm/s`, shape `[5,80]`, 80 gate depths each. This is a
    real live finite multiplexed acquisition and stored BDD (zero signal: no
    sensors attached).
  - Companion ASCII exports were written by the application alongside it
    (`helper-live-finite-01.ADD`, 7,327 bytes; `_Stat.ADD`, 5,853 bytes).
  - Restoration: the engine tail restored count 5, finite flag 0, participant
    10, then refused `check_images` on cached channel-10 word 93; the remaining
    route-1 and refresh 10/2/1 operations were run through the same port, and
    the provider restored CH1 gates 80→47. Final helper setup equals the
    pre-trial baseline; all ten TGC digests match; CH1/CH2/CH10 raw images
    match; channels 3–9 differ only in cached words 52/53/83; global
    `Mpx_Nb_Used_Channels` reads 2 and `Mpx_Simultaneous_Total_Gates` 160
    (stale derived counts from the pair configuration) while `Mpx_Mode`,
    participants, first channel, repeats, current channel and block count
    match. The manual store also changed the application's Store
    working-directory preference to the private store directory (a UI
    preference, not a parameter-image field; restore through the app UI if
    needed).
- **Helper Run live trial verified through the helper service backend**:
  after the same baseline was applied through the private provider
  (participants `[1,2]`, first 1, repeats 1, CH1/CH2 gates 80, 5 profiles
  each, manual), the helper service's `FiniteProviderBackend` read-back the
  setup (`read_back: true`) and `service.run` with name
  `helper-live-finite-06` returned `ok: true`,
  `outcome: "stored_and_restored"`, `restoration_owed: false`, and every
  verification check true (`controls_restored`, `multiplexing_disabled`,
  `participants_restored`, `trigger_unchanged`, `same_identity`,
  `ready_pending_zero_no_error`, `all_ten_tgc_unchanged`,
  `only_cached_words_differ`). The stored artifact is
  `helper-live-finite-06.BDD` — 32,616 bytes, SHA-256
  `17dc4036b8b8baeaebb5f7e2f610777397c432668dac2d8990f1d1b670522a12`,
  recording id `sha256:f70f2e880ef2c59449d77c9f8165c8eaf6846cc75b778fd8658a011529ff8c9c`,
  2 streams, channels 1/2, `[5,80]`, 80 gates. A direct CLI run through the
  same provider also finished `stored_and_restored` for
  `helper-live-finite-05.BDD` (SHA-256
  `5baf297856352ca516bf19224155caf57b4805460012406ee32b034b454fb2ad`).
  Configure was a single flag step, observation action `store_completed`, the
  app's Store dialog was committed automatically (`dialog_committed: true`,
  `stored: true`, 2 streams), and restoration was `flag:0` plus
  `refresh-manual(1)`.
  - The trial ran through a private provider that: re-references the phase
    engine to the live baseline and writes the reference from the current
    CH1/CH2 images; commits the Store dialog working directory when it differs;
    allows measured display-cache word 93 changes in image equality; and
    silences child-process chatter so the helper backend reads one JSON report
    from stdout. Public helper source is unchanged; the provider is still
    supplied explicitly.
  - The helper service Run API was exercised in the interactive session; the
    browser UI Run button itself was not clicked live (its offline browser
    checks remain 18).
  - **Private provider apply limitation**: changing both mux participants and
    repeat count (and/or first channel) in one apply sends one multi-operation
    actor plan; the application answers `pending command 2` after the first
    switch, so the second mux operation is refused. Sequential one-field
    applies succeed (three were used to reach the helper baseline and three to
    restore the owner baseline). Sequentialising the provider's mux apply is
    open.
  - **Display-cache word 93**: on routing back to CH1 the application changed
    channel image word 93 (`54→60` on the measured run), analogous to cached
    words 52/53/83 but not in the engine's declared cache map; a public
    engine would refuse it as `parameter_words_changed:1:93`. The private
    engine admits it as a display cache only; setup and TGC equality are
    unaffected.
  - After the helper trials the owner baseline was restored in three
    one-field provider applies: setup equals the owner backup, all ten TGC
    digests match, and raw-image differences are limited to cached words
    (`CH2: 52/53`, `CH3–9: 52/53/83`, `CH10: 53`). Global
    `Mpx_Nb_Used_Channels` reads 2 and `Mpx_Simultaneous_Total_Gates` 160
    while `Mpx_Mode`, participants, first channel, repeats, current channel
    and block count match the owner baseline.
- **Still refused without mutation**: assisted-channel writes (4–9),
  fractional/sub-second duration requests, TGC write/copy, quantity writes,
  native copy, complete-parameter-image equality checks.
- **Not yet covered**: same list plus helper-triggered live run through the
  existing Run button.

This measured only the bounded seam; it does not close ALT-2 field coverage or
the ALT-3 safe apply contract.

## Sources

- [Multiplexer manual chapter](manual-reference/11-using-the-multiplexer.md)
- [Multiplexer control notes](multiplexer-control-notes.md)
- [UI element index](ui-element-index.md): `UI-MENU-10`, `UI-OVERLAY-05`,
  `UI-OVERLAY-11`, `UI-OVERLAY-24`, `UI-SIDEBAR-01`, `UI-WINDOW-01`
- [Acquisition UI model](acquisition-ui-model.md) (`B02`, `B11`)
- [Helper interface contract](../helper-interface.md)
