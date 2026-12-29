"""Unified launcher for the Family Shopping List web app and Cloudflare Tunnel."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import secrets
import signal
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Sequence

import httpx
import uvicorn


from webapp.vendor.cloudflare_tunnel import CloudflareTunnel, NamedCloudflareTunnel
from webapp.vendor.win_runtime import (
    configure_utf8_stdio,
    install_proactor_disconnect_filter,
)
from webapp.server import DEFAULT_DATA_DIR, create_app
from webapp.waha_listener import run_waha_message_listener
from webapp.waha_sync import sync_url_to_waha_group

QUICK_TUNNEL_CONTAINER_PREFIX = "shopping_cf_tunnel_"
NAMED_TUNNEL_CONTAINER_PREFIX = "shopping_cf_named_"
_install_proactor_disconnect_filter = install_proactor_disconnect_filter


def _print_banner(local_url: str, public_url: str | None) -> None:
    print("\n" + "=" * 56)
    print("  Family Shopping List Web App")
    print("=" * 56)
    print(f"  Local URL:  {local_url}")
    if public_url:
        print(f"  Public URL: {public_url}")
    else:
        print("  Public URL: (disabled — running locally only)")
    print("  Press Ctrl+C to stop.")
    print("=" * 56 + "\n", flush=True)


async def _watch_tunnel_proc(
    proc_getter: Callable[[], subprocess.Popen[Any] | None],
    server: uvicorn.Server,
    stop_event: asyncio.Event,
) -> bool:
    """Poll the tunnel subprocess; trigger server shutdown if it dies unexpectedly.

    Returns True when the tunnel crashed unexpectedly, False on normal stop.
    """
    while not stop_event.is_set() and not server.should_exit:
        proc = proc_getter()
        if proc is not None and proc.poll() is not None:
            print(
                f"Cloudflare tunnel exited unexpectedly (code={proc.returncode}); restarting...",
                flush=True,
            )
            server.should_exit = True
            return True
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=2.0)
        except asyncio.TimeoutError:
            continue
    return False


async def _wait_or_stop(delay: float, stop_event: asyncio.Event | None) -> bool:
    if stop_event is None:
        await asyncio.sleep(delay)
        return False
    if stop_event.is_set():
        return True
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=delay)
        return True
    except asyncio.TimeoutError:
        return False


async def _wait_for_trycloudflare_dns(
    public_url: str,
    *,
    stop_event: asyncio.Event | None = None,
    timeout: float = 45.0,
    poll_interval: float = 2.0,
    extra_settle: float = 5.0,
    log: Callable[[str], None] = print,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bool:
    """Wait until a new trycloudflare.com hostname resolves via Cloudflare DoH.

    Querying Cloudflare DoH avoids triggering negative NXDOMAIN caching on local/ISP DNS
    resolvers before the new random subdomain finishes propagating.
    """
    host = (urllib.parse.urlparse(public_url).hostname or "").strip().lower()
    if not host.endswith(".trycloudflare.com"):
        return True

    deadline = asyncio.get_running_loop().time() + timeout
    try:
        async with httpx.AsyncClient(timeout=5.0, transport=transport) as client:
            while asyncio.get_running_loop().time() < deadline:
                if stop_event is not None and stop_event.is_set():
                    return False
                try:
                    resp = await client.get(
                        "https://cloudflare-dns.com/dns-query",
                        params={"name": host, "type": "A"},
                        headers={"Accept": "application/dns-json"},
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        if isinstance(data, dict) and data.get("Status") == 0 and data.get("Answer"):
                            if extra_settle > 0:
                                if await _wait_or_stop(extra_settle, stop_event):
                                    return False
                            return True
                except Exception:
                    pass
                if await _wait_or_stop(poll_interval, stop_event):
                    return False
    except Exception:
        pass

    log(
        f"Note: DNS for {host} did not confirm via DoH within {int(timeout)}s; continuing."
    )
    return False


async def _serve(args: argparse.Namespace) -> int:
    install_proactor_disconnect_filter(asyncio.get_running_loop())
    resolved_data_dir = Path(args.data_dir) if args.data_dir is not None else DEFAULT_DATA_DIR
    if args.no_token:
        access_token: str | None = None
    elif (args.access_token or "").strip():
        access_token = args.access_token.strip()
    elif args.tunnel == "quick":
        access_token = secrets.token_urlsafe(16)
    else:
        access_token = None
    app = create_app(data_dir=resolved_data_dir, access_token=access_token)
    config = uvicorn.Config(
        app,
        host=args.host,
        port=args.port,
        proxy_headers=True,
        forwarded_allow_ips="*",
        log_level="info",
    )
    server = uvicorn.Server(config)
    local_url = f"http://{args.host}:{args.port}"
    stop_event = asyncio.Event()
    tunnel_crashed = False

    def _request_shutdown(_signum: int, _frame: Any) -> None:
        server.should_exit = True
        stop_event.set()

    for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            with contextlib.suppress(OSError, ValueError):
                signal.signal(sig, _request_shutdown)

    server_task = asyncio.create_task(server.serve())
    watch_task: asyncio.Task[bool] | None = None
    waha_task: asyncio.Task[bool] | None = None
    listener_task: asyncio.Task[None] | None = None
    internal_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    internal_api_url = f"http://{internal_host}:{args.port}"
    try:
        # Wait briefly so socket binds before tunnel starts
        while not server.started and not server_task.done():
            await asyncio.sleep(0.05)
        if server_task.done():
            if not server_task.cancelled():
                exc = server_task.exception()
                if isinstance(exc, SystemExit) and isinstance(exc.code, int):
                    return exc.code
            return 1

        if not args.no_waha and not args.no_waha_listener:
            listener_task = asyncio.create_task(
                run_waha_message_listener(
                    data_dir=resolved_data_dir,
                    api_base_url=internal_api_url,
                    get_catalog_names=lambda: [i["name"] for i in app.state.store.get_all_items()],
                    group_name_override=args.waha_group,
                    stop_event=stop_event,
                    log=lambda msg: print(msg, flush=True),
                )
            )

        if args.tunnel == "none":
            _print_banner(local_url, None)
            await server_task
        elif args.tunnel == "quick":
            tunnel = CloudflareTunnel(
                local_port=args.port,
                mode=args.tunnel_backend,
                container_prefix=QUICK_TUNNEL_CONTAINER_PREFIX,
                log=lambda msg: print(msg, flush=True),
            )
            async with tunnel as public_url:
                print("Waiting for trycloudflare DNS propagation...", flush=True)
                await _wait_for_trycloudflare_dns(
                    public_url,
                    stop_event=stop_event,
                    log=lambda msg: print(msg, flush=True),
                )
                if stop_event.is_set():
                    return 0
                shared_url = f"{public_url}/k/{access_token}" if access_token else public_url
                _print_banner(local_url, shared_url)
                waha_task = asyncio.create_task(
                    sync_url_to_waha_group(
                        shared_url,
                        data_dir=resolved_data_dir,
                        group_name_override=args.waha_group,
                        disabled=args.no_waha,
                        stop_event=stop_event,
                        log=lambda msg: print(msg, flush=True),
                    )
                )
                watch_task = asyncio.create_task(
                    _watch_tunnel_proc(lambda: tunnel.process, server, stop_event)
                )
                await server_task
        else:
            named_tunnel = NamedCloudflareTunnel(
                token=args.tunnel_token,
                mode=args.tunnel_backend,
                container_prefix=NAMED_TUNNEL_CONTAINER_PREFIX,
            )
            async with named_tunnel as label:
                _print_banner(local_url, label)
                watch_task = asyncio.create_task(
                    _watch_tunnel_proc(lambda: named_tunnel.process, server, stop_event)
                )
                await server_task
    except asyncio.CancelledError:
        pass
    finally:
        stop_event.set()
        server.should_exit = True
        if listener_task is not None and not listener_task.done():
            listener_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await listener_task
        if waha_task is not None and not waha_task.done():
            waha_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await waha_task
        if watch_task is not None:
            try:
                tunnel_crashed = await watch_task
            except (asyncio.CancelledError, Exception):
                watch_task.cancel()
        if not server_task.done():
            with contextlib.suppress(asyncio.CancelledError):
                await server_task
    return 2 if tunnel_crashed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the Family Shopping List web app with optional Cloudflare Tunnel."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1).")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PORT", "8765")),
        help="Bind port (default: 8765 or PORT env var).",
    )
    parser.add_argument(
        "--tunnel",
        choices=("quick", "none", "named"),
        default="quick",
        help="Tunnel mode: 'quick' (trycloudflare.com), 'none' (local), or 'named' (custom domain token).",
    )
    parser.add_argument(
        "--tunnel-backend",
        choices=("auto", "cloudflared", "docker"),
        default="auto",
        help="Tunnel binary backend (default: auto).",
    )
    parser.add_argument(
        "--tunnel-token",
        default=os.environ.get("CLOUDFLARE_TUNNEL_TOKEN", ""),
        help="Token for --tunnel named (defaults to CLOUDFLARE_TUNNEL_TOKEN env var).",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path(os.environ["DATA_DIR"]) if os.environ.get("DATA_DIR", "").strip() else None,
        help="Override data directory for SQLite DB and uploaded images (default: DATA_DIR env var or ./data).",
    )
    parser.add_argument(
        "--no-waha",
        action="store_true",
        help="Disable WAHA group description sync and message listener.",
    )
    parser.add_argument(
        "--no-waha-listener",
        action="store_true",
        help="Disable only the WAHA incoming message listener (keeps description sync).",
    )
    parser.add_argument(
        "--waha-group",
        default=None,
        help="Override the target WhatsApp group name configured in data/waha.json.",
    )
    parser.add_argument(
        "--access-token",
        default=os.environ.get("ACCESS_TOKEN", ""),
        help="Optional fixed URL access token (/k/<token>); random per launch for quick tunnels if omitted.",
    )
    parser.add_argument(
        "--no-token",
        action="store_true",
        help="Disable URL access token protection on the public tunnel.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    configure_utf8_stdio(line_buffering=True)
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return asyncio.run(_serve(args))
    except KeyboardInterrupt:
        print("\nShutting down...")
        return 0
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
