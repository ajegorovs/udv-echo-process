"""``udv-helper`` — serve the local helper UI and its JSON API."""

from __future__ import annotations

import argparse
from pathlib import Path

from udv_echo_process.helper.backend import (
    FiniteProviderBackend,
    UnconfiguredBackend,
)
from udv_echo_process.helper.server import create_server
from udv_echo_process.helper.service import HelperService
from udv_echo_process.helper.store import PresetStore


def build_service(args: argparse.Namespace) -> HelperService:
    data_dir = Path(args.data_dir)
    store = PresetStore(data_dir)
    if args.provider is not None or args.config is not None:
        backend = FiniteProviderBackend(
            provider=args.provider,
            config=args.config,
            store_directory=Path(args.store_dir),
            data_dir=data_dir,
            expect_mode=args.expect_mode,
            observe_timeout_s=args.observe_timeout_s,
            poll_s=args.poll_s,
            attachment_window_s=args.attachment_window_s,
            run_timeout_s=args.run_timeout_s,
        )
    else:
        backend = UnconfiguredBackend(Path(args.store_dir))
    return HelperService(store=store, backend=backend, data_dir=data_dir)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="udv-helper",
        description=(
            "Serve the local UDV helper UI. No instrument action is performed unless "
            "--provider and --config are supplied and the operator starts a run."
        ),
    )
    parser.add_argument(
        "--host", default="127.0.0.1", help="Loopback host only (default 127.0.0.1)."
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("outputs/helper"),
        help="Helper data directory for presets.json and run definitions.",
    )
    parser.add_argument(
        "--store-dir",
        type=Path,
        default=Path("outputs/live/store"),
        help="Existing UDOP Store directory for stored BDD recordings.",
    )
    parser.add_argument("--provider", type=Path, default=None)
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument(
        "--expect-mode", choices=("instrument", "simulation"), default="instrument"
    )
    parser.add_argument("--observe-timeout-s", type=float, default=25.0)
    parser.add_argument("--poll-s", type=float, default=0.2)
    parser.add_argument("--attachment-window-s", type=float, default=4.0)
    parser.add_argument("--run-timeout-s", type=float, default=180.0)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    service = build_service(args)
    try:
        server = create_server(
            service, host=args.host, port=args.port, quiet=args.quiet
        )
    except ValueError as exc:
        parser.error(str(exc))
    except OSError as exc:
        parser.error(f"cannot bind {args.host}:{args.port}: {exc}")
    host, port = server.server_address[:2]
    print(f"udv-helper: http://{host}:{port}/", flush=True)
    print(
        f"udv-helper: backend={service.backend.status().detail}", flush=True
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
