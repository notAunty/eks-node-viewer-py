"""Collect cluster state by shelling out to kubectl."""

from __future__ import annotations

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor

from .model import Snapshot, build_snapshot

TIMEOUT_SECONDS = 60


class KubectlError(Exception):
    pass


def _run(*args: str) -> str:
    try:
        result = subprocess.run(
            ["kubectl", *args],
            check=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            timeout=TIMEOUT_SECONDS,
        )
    except FileNotFoundError:
        raise KubectlError("kubectl not found on PATH") from None
    except subprocess.TimeoutExpired:
        raise KubectlError(f"kubectl {args[0]} timed out after {TIMEOUT_SECONDS}s") from None
    if result.returncode:
        lines = result.stderr.strip().splitlines()
        raise KubectlError(lines[-1] if lines else f"kubectl exited with {result.returncode}")
    return result.stdout


class Kubectl:
    def __init__(self, context: str | None = None):
        if context is None:
            try:
                context = _run("config", "current-context").strip()
            except KubectlError:
                context = ""  # in-cluster credentials work without a context
        self.context = context
        # Pinned so that switching context in another shell cannot change what a running watch shows.
        self._flags = [f"--context={context}"] if context else []

    def snapshot(self) -> Snapshot:
        with ThreadPoolExecutor() as pool:
            nodes = pool.submit(_run, "get", "nodes", "-o", "json", *self._flags)
            pods = pool.submit(_run, "get", "pods", "-A", "-o", "json", *self._flags)
            top = pool.submit(_run, "top", "nodes", "--no-headers", *self._flags)
        usage = metrics_error = None
        try:
            usage = top.result()
        except KubectlError as error:
            metrics_error = str(error)
        return build_snapshot(
            self.context or "(none)",
            json.loads(nodes.result()),
            json.loads(pods.result()),
            usage,
            metrics_error,
        )
