"""Command line entry point."""

from __future__ import annotations

import argparse
import math
import os
import signal
import sys
import termios
import threading
import time
import tty
from collections.abc import Iterator
from contextlib import contextmanager

from rich.console import Console
from rich.live import Live

from .kubectl import Kubectl, KubectlError
from .render import render

SORT_KEYS = ["name", *(f"{r}-{m}" for r in ("cpu", "mem") for m in ("use", "req", "lim"))]
PIPED_WIDTH = 140


def _interval(value: str) -> float:
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return seconds


def _labels(value: str) -> list[str]:
    return [label.strip() for label in value.split(",") if label.strip()]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="eks-node-viewer-py",
        description="Compare node usage, pod requests and pod limits against allocatable capacity.",
    )
    parser.add_argument("--context", help="kubeconfig context (default: current context)")
    parser.add_argument(
        "--interval", type=_interval, default=5, metavar="SECONDS", help="refresh interval (default: 5)"
    )
    parser.add_argument("--once", action="store_true", help="print once and exit (implied when piped)")
    parser.add_argument(
        "--sort", choices=SORT_KEYS, default="name", help="node order; resource keys sort highest first"
    )
    parser.add_argument("--extra-labels", type=_labels, default=[], metavar="KEY,KEY", help="node labels to display")
    return parser.parse_args(argv)


@contextmanager
def quit_on_q() -> Iterator[None]:
    if not sys.stdin.isatty():
        yield
        return
    fd = sys.stdin.fileno()

    def read_keys() -> None:
        while key := os.read(fd, 1):
            if key == b"q":
                # Interrupt the whole group, as Ctrl-C does, so a slow kubectl call does not delay the exit.
                os.killpg(0, signal.SIGINT)
                return

    original = termios.tcgetattr(fd)
    tty.setcbreak(fd, termios.TCSANOW)  # the default mode would discard a q pressed during startup
    threading.Thread(target=read_keys, daemon=True).start()
    try:
        yield
    finally:
        termios.tcsetattr(fd, termios.TCSAFLUSH, original)


def watch(client: Kubectl, console: Console, args: argparse.Namespace) -> None:
    with console.status("Querying cluster"):
        snapshot = client.snapshot()
    error = None

    with Live(console=console, screen=True, auto_refresh=False) as live:
        while True:
            deadline = time.monotonic() + args.interval
            drawn_size = None
            while (remaining := deadline - time.monotonic()) > 0 or drawn_size is None:
                if console.size != drawn_size:
                    drawn_size = console.size
                    width, height = drawn_size
                    frame = render(snapshot, width, height, args.sort, args.extra_labels, error)
                    live.update(frame, refresh=True)
                time.sleep(max(0, min(remaining, 0.25)))
            try:
                snapshot, error = client.snapshot(), None
            except KubectlError as failure:
                error = str(failure)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    console = Console(highlight=False)
    if not console.is_terminal:
        console = Console(highlight=False, width=int(os.environ.get("COLUMNS") or PIPED_WIDTH))
    try:
        client = Kubectl(args.context)
        if args.once or not console.is_terminal:
            snapshot = client.snapshot()
            console.print(render(snapshot, console.width, None, args.sort, args.extra_labels))
        else:
            with quit_on_q():
                watch(client, console, args)
    except KubectlError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130 if args.once else 0
    return 0
