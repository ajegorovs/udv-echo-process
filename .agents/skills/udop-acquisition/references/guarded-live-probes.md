# Guarded GUI probe dispatch and evidence

Use this branch for an authorized live GUI probe. Start with read-only source and saved evidence; do not dispatch hardware/UI actions to validate a documentation change.

1. Read `tools/live/README.md`, `tools/live/dispatch.sh` and `tools/live/task_run.py` from the active checkout. Confirm the scheduled action, working tree, interactive session, interpreter, target and argument transport before dispatch. A worktree does not inherit the primary checkout's dispatcher safely. Never proceed on a stale target or substitute an untracked probe without explicit scope.
2. Establish the target application, focused state where required, and operation budget. Prefer the supported read-only status path. A parameter write requires the operator's authorization, a before snapshot, explicit allowed differences, a guarded single operation and a defined restoration route. If the target, pending state or previous outcome is uncertain, stop and reconcile; do not retry a write to find out what happened.
3. Read the child's exit marker and structured evidence independently. A successful dispatch does not establish executable outcome, stored data or restored state. Verify a stored point by decoding its artifact, and verify restoration by a fresh read. Report unknown effects and outstanding restoration separately from clean refusals.

Use `docs/dop3000/device-verification.md` for acceptance, the selected project plan for control-specific constraints, and the existing live-run and parameter-probing references for supported routes. The archived predecessor is available for provenance, not a substitute for validating current commands and selectors.
