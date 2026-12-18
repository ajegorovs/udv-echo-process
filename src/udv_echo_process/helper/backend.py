"""Explicit instrument seam for the helper.

A run maps the helper's validated setup onto the existing public finite
invocation and executes ``udv-acquire finite`` as a child process with an
explicitly supplied private provider and configuration. Configuration read and
apply use optional exports in the same trusted provider module
(``helper_read_configuration`` / ``helper_apply_configuration``); the provider
owns native ordering, admission and read-back, while this module only validates
the returned setup and preserves the report. No provider is bundled or selected
implicitly; without one every run/read/apply is refused. Native channel
read/write, duration normalization and copy are not implemented here.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Protocol

from udv_echo_process.models.base import ValueModel

#: Channel values the finite request actually carries to a provider.
FINITE_CONTRACT_FIELDS = (
    "channel",
    "quantity",
    "frequency_khz",
    "profiles",
    "gates",
    "prf_us",
    "emissions",
)
#: Helper fields that are operator declarations in this slice, not applied.
RUN_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")

DECLARATION_ONLY_FIELDS = (
    "probe",
    "first_gate_mm",
    "resolution_mm",
    "sound_speed_ms",
    "burst_length",
    "angle_deg",
)


class HelperRefusal(ValueError):
    """A helper operation is refused with a stable reason code."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        self.code = code
        self.detail = detail or code
        super().__init__(self.detail)


class BackendStatus(ValueModel):
    """What the helper can honestly claim about its instrument seam."""

    configured: bool
    run_supported: bool
    mode: str | None
    provider_present: bool
    config_present: bool
    store_directory: str
    detail: str
    configuration_read_supported: bool = False
    configuration_apply_supported: bool = False


class HelperBackend(Protocol):
    def status(self) -> BackendStatus: ...

    def run(self, setup, name: str) -> dict: ...

    def read_configuration(self) -> dict: ...

    def apply_configuration(self, setup) -> dict: ...


def _provider_exports(provider: Path | None) -> set[str]:
    """Statically inspect a trusted provider file for optional helper exports."""
    if provider is None or not provider.is_file():
        return set()
    try:
        tree = ast.parse(provider.read_text(encoding="utf-8"), filename=str(provider))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return set()
    return {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _load_provider(provider: Path):
    name = f"udv_helper_provider_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(name, provider)
    if spec is None or spec.loader is None:
        raise ImportError("provider module is unloadable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(name, None)
    return module


def finite_definition(setup) -> dict:
    """Map one validated helper setup onto the public finite request.

    Only what the existing public finite contract can express is passed. The
    mapping refuses rather than silently dropping repeats, visit order or a
    duration-entry block; other helper fields remain declarations.
    """
    from udv_echo_process.acquire.finite_workflow import FiniteChannel

    mux = setup.mux
    if mux.repeats != 1:
        raise HelperRefusal(
            "finite_contract_requires_single_sequence",
            "The current finite backend permits exactly one sequence; set repeats to 1.",
        )
    participants = tuple(sorted(mux.participants))
    if mux.first_channel != participants[0]:
        raise HelperRefusal(
            "first_channel_not_supported_by_finite_slice",
            "The finite backend visits participating channels in ascending order; "
            f"first channel must be {participants[0]}.",
        )
    channels = []
    for configuration in setup.channels:
        if configuration.channel not in participants:
            continue
        if configuration.block_entry != "profiles":
            raise HelperRefusal(
                "duration_entry_not_supported",
                f"Channel {configuration.channel} uses duration entry; this slice "
                "carries profile counts only and does no duration normalization.",
            )
        channels.append(
            FiniteChannel(
                channel=configuration.channel,
                quantity=configuration.quantity,
                frequency_khz=configuration.frequency_khz,
                profiles=configuration.block_profiles,
                gates=configuration.gates,
                prf_us=configuration.prf_us,
                emissions=configuration.emissions,
            ).model_dump(mode="json")
        )
    return {"channels": channels, "sequences": 1}


class UnconfiguredBackend:
    """No provider was supplied; the helper is configuration-only."""

    def __init__(self, store_directory: Path) -> None:
        self.store_directory = Path(store_directory).expanduser().resolve()

    def status(self) -> BackendStatus:
        return BackendStatus(
            configured=False,
            run_supported=False,
            mode=None,
            provider_present=False,
            config_present=False,
            store_directory=str(self.store_directory),
            detail="No private provider/configuration supplied; runs are refused.",
        )

    def _refusal(self, detail: str) -> dict:
        return {
            "ok": False,
            "outcome": "refused",
            "reason": "backend_not_configured",
            "detail": detail,
            "restoration_owed": False,
        }

    def run(self, setup, name: str) -> dict:
        return self._refusal("Start the helper with an explicit --provider and --config.")

    def read_configuration(self) -> dict:
        return self._refusal("Configuration read requires an explicit trusted provider.")

    def apply_configuration(self, setup) -> dict:
        return self._refusal("Configuration apply requires an explicit trusted provider.")


class FiniteProviderBackend:
    """Execute finite runs and optional configuration operations via a provider."""

    def __init__(
        self,
        *,
        provider: Path | None,
        config: Path | None,
        store_directory: Path,
        data_dir: Path,
        expect_mode: str = "instrument",
        observe_timeout_s: float = 25.0,
        poll_s: float = 0.2,
        attachment_window_s: float = 4.0,
        run_timeout_s: float = 180.0,
    ) -> None:
        self.provider = (
            Path(provider).expanduser().resolve() if provider is not None else None
        )
        self.config = Path(config).expanduser().resolve() if config is not None else None
        self.store_directory = Path(store_directory).expanduser().resolve()
        self.data_dir = Path(data_dir).expanduser().resolve()
        self.expect_mode = expect_mode
        self.observe_timeout_s = observe_timeout_s
        self.poll_s = poll_s
        self.attachment_window_s = attachment_window_s
        self.run_timeout_s = run_timeout_s

    def status(self) -> BackendStatus:
        provider_present = bool(self.provider and self.provider.is_file())
        config_present = bool(self.config and self.config.is_file())
        store_present = self.store_directory.is_dir()
        configured = bool(
            self.provider and self.config and provider_present and config_present
        )
        exports = _provider_exports(self.provider) if configured else set()
        read_supported = configured and "helper_read_configuration" in exports
        apply_supported = configured and "helper_apply_configuration" in exports
        if configured and not store_present:
            detail = (
                f"Store directory is missing: {self.store_directory}. "
                "No run is possible until it exists."
            )
        elif configured:
            detail = (
                f"Finite provider configured ({self.expect_mode}); "
                f"configuration read={'yes' if read_supported else 'no'}, "
                f"apply={'yes' if apply_supported else 'no'}."
            )
        elif self.provider is None and self.config is None:
            detail = "No private provider/configuration supplied; runs are refused."
        else:
            detail = "Provider or configuration path is missing; runs are refused."
        return BackendStatus(
            configured=configured,
            run_supported=configured and store_present,
            mode=self.expect_mode if configured else None,
            provider_present=provider_present,
            config_present=config_present,
            store_directory=str(self.store_directory),
            detail=detail,
            configuration_read_supported=read_supported,
            configuration_apply_supported=apply_supported,
        )

    def run(self, setup, name: str) -> dict:
        if not isinstance(name, str) or not RUN_NAME_PATTERN.fullmatch(name):
            return {
                "ok": False,
                "outcome": "refused",
                "reason": "run_name_invalid",
                "detail": "Use a filename stem: letters/digits/underscore/hyphen, no path or extension.",
                "restoration_owed": False,
            }
        status = self.status()
        if not status.run_supported:
            return {
                "ok": False,
                "outcome": "refused",
                "reason": "backend_not_configured",
                "detail": status.detail,
                "restoration_owed": False,
            }
        try:
            definition = finite_definition(setup)
        except HelperRefusal as exc:
            return {
                "ok": False,
                "outcome": "refused",
                "reason": exc.code,
                "detail": exc.detail,
                "restoration_owed": False,
            }
        runs = self.data_dir / "runs"
        runs.mkdir(parents=True, exist_ok=True)
        definition_path = runs / f"{name}.definition.json"
        try:
            if definition_path.parent.resolve() != runs.resolve():
                raise OSError("definition path escaped the runs directory")
            with definition_path.open("x", encoding="utf-8") as stream:
                json.dump(definition, stream, indent=2)
                stream.write("\n")
        except FileExistsError:
            return {
                "ok": False,
                "outcome": "refused",
                "reason": "run_name_definition_exists",
                "detail": f"A definition for {name!r} was already used; choose a new name.",
                "restoration_owed": False,
            }
        except OSError as exc:
            return {
                "ok": False,
                "outcome": "refused",
                "reason": "run_definition_unwritable",
                "detail": f"The run definition could not be written: {exc}",
                "restoration_owed": False,
            }
        src = Path(__file__).resolve().parents[2]
        env = os.environ.copy()
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            str(src) if not existing else str(src) + os.pathsep + existing
        )
        command = [
            sys.executable,
            "-m",
            "udv_echo_process.cli",
            "acquire",
            "finite",
            "--provider",
            str(self.provider),
            "--config",
            str(self.config),
            "--definition",
            str(definition_path),
            "--name",
            name,
            "--store-dir",
            str(self.store_directory),
            "--expect-mode",
            self.expect_mode,
            "--observe-timeout-s",
            str(self.observe_timeout_s),
            "--poll-s",
            str(self.poll_s),
            "--attachment-window-s",
            str(self.attachment_window_s),
            "--execute",
        ]
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=self.run_timeout_s,
                cwd=str(src.parent),
                env=env,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "outcome": "refused",
                "reason": "backend_run_timeout",
                "detail": "Provider command exceeded the helper's run timeout.",
                "restoration_owed": True,
                "operator_fallback": (
                    "The child process was terminated; this is not a hardware abort. "
                    "Inspect UDOP state before any further action."
                ),
            }
        try:
            report = json.loads(completed.stdout)
        except json.JSONDecodeError:
            return {
                "ok": False,
                "outcome": "refused",
                "reason": "backend_report_unreadable",
                "detail": (
                    f"Provider command exited {completed.returncode}; "
                    f"stderr: {completed.stderr.strip()[:400]}"
                ),
                "restoration_owed": True,
            }
        if not isinstance(report, dict):
            report = {}
        report.setdefault("ok", False)
        report.setdefault("outcome", "refused")
        report["helper_exit_code"] = completed.returncode
        if not report.get("ok"):
            report.setdefault("restoration_owed", False)
        result = {
            "ok": bool(report.get("ok")),
            "outcome": str(report.get("outcome")),
            "reported": report,
        }
        for key in (
            "reason",
            "detail",
            "artifact",
            "restoration_owed",
            "operator_fallback",
            "residual",
            "verification",
            "store",
        ):
            if key in report:
                result[key] = report[key]
        result.setdefault("restoration_owed", False)
        result["declaration_only_fields"] = list(DECLARATION_ONLY_FIELDS)
        return result

    def _configuration_call(self, export: str, **kwargs) -> dict:
        from udv_echo_process.helper.models import HelperSetup

        status = self.status()
        if not status.configured:
            return {
                "ok": False,
                "outcome": "refused",
                "reason": "backend_not_configured",
                "detail": status.detail,
            }
        try:
            assert self.provider is not None
            module = _load_provider(self.provider)
        except Exception as exc:  # noqa: BLE001 - trusted provider boundary
            return {
                "ok": False,
                "outcome": "refused",
                "reason": "configuration_provider_error",
                "detail": f"{type(exc).__name__}: {exc}",
            }
        function = getattr(module, export, None)
        if not callable(function):
            return {
                "ok": False,
                "outcome": "refused",
                "reason": "configuration_provider_missing",
                "detail": f"Provider does not export {export}.",
            }
        try:
            result = function(config_path=self.config, **kwargs)
        except Exception as exc:  # noqa: BLE001 - trusted provider boundary
            return {
                "ok": False,
                "outcome": "refused",
                "reason": "configuration_provider_error",
                "detail": f"{type(exc).__name__}: {exc}",
            }
        if not isinstance(result, dict):
            return {
                "ok": False,
                "outcome": "refused",
                "reason": "configuration_provider_invalid_result",
                "detail": f"{export} must return an object.",
            }
        if result.get("ok") is not True:
            refused = dict(result)
            refused["ok"] = False
            refused["outcome"] = str(result.get("outcome") or "refused")
            refused["reason"] = str(result.get("reason") or "configuration_refused")
            refused["detail"] = str(result.get("detail") or "")
            return refused
        output = dict(result)
        output["ok"] = True
        output.setdefault("outcome", "ok")
        for key in ("read_back", "instrument_read_back"):
            if key in output and not isinstance(output[key], bool):
                return {
                    "ok": False,
                    "outcome": "refused",
                    "reason": "configuration_provider_invalid_result",
                    "detail": f"{key} must be a boolean.",
                }
        if "setup" in result:
            try:
                setup = HelperSetup.model_validate(result["setup"])
            except Exception as exc:  # noqa: BLE001 - provider payload validation
                return {
                    "ok": False,
                    "outcome": "refused",
                    "reason": "configuration_provider_invalid_setup",
                    "detail": str(exc),
                }
            output["setup"] = setup.model_dump(mode="json")
        return output

    def read_configuration(self) -> dict:
        result = self._configuration_call("helper_read_configuration")
        if result.get("ok") and "setup" not in result:
            return {
                "ok": False,
                "outcome": "refused",
                "reason": "configuration_provider_invalid_result",
                "detail": "Read result must include a validated setup.",
            }
        if result.get("ok") and not isinstance(result.get("read_back"), bool):
            return {
                "ok": False,
                "outcome": "refused",
                "reason": "configuration_provider_invalid_result",
                "detail": "Read result must state read_back as a boolean.",
            }
        return result

    def apply_configuration(self, setup) -> dict:
        result = self._configuration_call(
            "helper_apply_configuration", setup=setup.model_dump(mode="json")
        )
        if result.get("ok"):
            result.setdefault("setup", setup.model_dump(mode="json"))
            read_back = result.get("read_back")
            if read_back is None:
                read_back = result.get("instrument_read_back")
            if read_back is None:
                read_back = False
            if not isinstance(read_back, bool):
                return {
                    "ok": False,
                    "outcome": "refused",
                    "reason": "configuration_provider_invalid_result",
                    "detail": "read_back/instrument_read_back must be a boolean.",
                }
            result["read_back"] = read_back
            result["instrument_read_back"] = read_back
        return result
