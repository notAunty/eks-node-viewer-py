"""Turn kubectl output into per-node and cluster-wide totals."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from .quantity import parse_quantity

RESOURCES = ("cpu", "memory")
ZERO = Decimal(0)
INSTANCE_LABELS = ("node.kubernetes.io/instance-type", "beta.kubernetes.io/instance-type")
ZONE_LABELS = ("topology.kubernetes.io/zone", "failure-domain.beta.kubernetes.io/zone")
CAPACITY_LABELS = (
    "karpenter.sh/capacity-type",
    "eks.amazonaws.com/capacityType",
    "eks.amazonaws.com/compute-type",
)


@dataclass
class Totals:
    allocatable: Decimal = ZERO
    requests: Decimal = ZERO
    limits: Decimal = ZERO
    usage: Decimal | None = None  # None means unknown, which must never render as 0%

    def percent(self, metric: str) -> Decimal | None:
        value = getattr(self, metric)
        if value is None or not self.allocatable:
            return None
        return value / self.allocatable * 100

    @property
    def bursting(self) -> bool:
        return self.usage is not None and self.usage > self.requests


def _new_totals() -> dict[str, Totals]:
    return {resource: Totals() for resource in RESOURCES}


@dataclass
class Node:
    name: str
    status: str = "NotReady"
    pod_capacity: int = 0
    pods: int = 0
    labels: dict[str, str] = field(default_factory=dict)
    totals: dict[str, Totals] = field(default_factory=_new_totals)

    def label(self, keys: Iterable[str]) -> str:
        return next((self.labels[key] for key in keys if self.labels.get(key)), "")

    @property
    def capacity_type(self) -> str:
        return self.label(CAPACITY_LABELS).lower().replace("_", "-")


@dataclass
class Snapshot:
    context: str
    nodes: list[Node]
    pending: int = 0
    running: int = 0
    bound: int = 0
    metrics_error: str | None = None
    taken_at: datetime = field(default_factory=datetime.now)

    @property
    def nodes_with_usage(self) -> int:
        return sum(node.totals["cpu"].usage is not None for node in self.nodes)

    def cluster(self, resource: str) -> Totals:
        parts = [node.totals[resource] for node in self.nodes]
        known = [part.usage for part in parts if part.usage is not None]
        return Totals(
            allocatable=sum((part.allocatable for part in parts), ZERO),
            requests=sum((part.requests for part in parts), ZERO),
            limits=sum((part.limits for part in parts), ZERO),
            usage=sum(known, ZERO) if known else None,
        )


def pod_total(spec: dict, kind: str, resource: str) -> Decimal:
    """Effective pod requests or limits, computed the way the scheduler does."""

    def amount(owner: dict) -> Decimal:
        return parse_quantity(((owner.get("resources") or {}).get(kind) or {}).get(resource))

    # Sidecars keep running beside later init containers and the main containers,
    # while ordinary init containers run one at a time and only set a peak.
    sidecars = init_peak = ZERO
    for container in spec.get("initContainers") or []:
        if container.get("restartPolicy") == "Always":
            sidecars += amount(container)
            init_peak = max(init_peak, sidecars)
        else:
            init_peak = max(init_peak, sidecars + amount(container))
    total = max(sidecars + sum(map(amount, spec.get("containers") or []), ZERO), init_peak)

    total = amount(spec) or total  # pod-level resources override the container sum
    if kind == "requests" or total:
        total += parse_quantity((spec.get("overhead") or {}).get(resource))
    return total


def _parse_node(item: dict) -> Node:
    status = item.get("status") or {}
    ready = any(
        condition.get("type") == "Ready" and condition.get("status") == "True"
        for condition in status.get("conditions") or []
    )
    allocatable = status.get("allocatable") or {}
    node = Node(
        name=item["metadata"]["name"],
        status="Ready" if ready else "NotReady",
        pod_capacity=int(parse_quantity(allocatable.get("pods"))),
        labels=item["metadata"].get("labels") or {},
    )
    if (item.get("spec") or {}).get("unschedulable"):
        node.status += ",Cordoned"
    for resource in RESOURCES:
        node.totals[resource].allocatable = parse_quantity(allocatable.get(resource))
    return node


def parse_top(output: str) -> dict[str, dict[str, Decimal]]:
    """Parse `kubectl top nodes --no-headers`, skipping nodes with unknown usage."""
    usage = {}
    for line in output.splitlines():
        fields = line.split()
        try:
            name, cpu, _, memory = fields[:4]
            usage[name] = {"cpu": parse_quantity(cpu), "memory": parse_quantity(memory)}
        except ValueError:
            continue
    return usage


def build_snapshot(
    context: str, nodes: dict, pods: dict, top: str | None, metrics_error: str | None = None
) -> Snapshot:
    by_name = {node.name: node for node in map(_parse_node, nodes["items"])}
    snapshot = Snapshot(context, list(by_name.values()), metrics_error=metrics_error)

    for name, usage in parse_top(top or "").items():
        if name in by_name:
            for resource in RESOURCES:
                by_name[name].totals[resource].usage = usage[resource]

    for pod in pods["items"]:
        phase = (pod.get("status") or {}).get("phase")
        if phase in ("Succeeded", "Failed"):
            continue
        spec = pod.get("spec") or {}
        snapshot.pending += phase == "Pending"
        snapshot.running += phase == "Running"
        snapshot.bound += bool(spec.get("nodeName"))
        node = by_name.get(spec.get("nodeName"))
        if node is None:
            continue
        node.pods += 1
        for resource in RESOURCES:
            node.totals[resource].requests += pod_total(spec, "requests", resource)
            node.totals[resource].limits += pod_total(spec, "limits", resource)
    return snapshot
