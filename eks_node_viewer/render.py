"""Render a snapshot as styled terminal text."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from rich.text import Text

from .model import INSTANCE_LABELS, RESOURCES, ZONE_LABELS, Node, Snapshot, Totals

NODE_BAR = 20
# Requested space shares the usage hue because two shades of grey look alike on light terminals.
USED, SLACK, FREE = ("█", "green"), ("▒", "green"), ("░", "bright_black")
# CPU bursting is only throttled, while memory above requests risks eviction or an OOM kill.
BURST = {"cpu": ("▓", "cyan"), "memory": ("!", "bold red")}
SHORT = {"cpu": "cpu", "memory": "mem"}
SEVERE_MEMORY_LIMIT = 150
MIN_NAME, GAP = 14, "  "


def bar(totals: Totals, resource: str, width: int) -> Text:
    def cells(value: Decimal) -> int:
        if not totals.allocatable:
            return 0
        return min(width, int(value / totals.allocatable * width + Decimal("0.5")))

    requested, used, burst = cells(totals.requests), 0, 0
    if totals.bursting:
        # Always leave one burst cell, however small the spillover or full the bar.
        used = min(requested, width - 1)
        burst = max(cells(totals.usage) - used, 1)
    elif totals.usage is not None:
        used = cells(totals.usage)
    slack = 0 if burst else requested - used
    free = width - used - burst - slack
    segments = ((USED, used), (BURST[resource], burst), (SLACK, slack), (FREE, free))
    return Text.assemble(*((glyph * count, style) for (glyph, style), count in segments))


def percent(totals: Totals, resource: str, metric: str) -> Text:
    value = totals.percent(metric)
    if value is None:
        return Text("n/a", "dim")
    text = Text(f"{value:.0f}%")
    if metric == "usage" and totals.bursting:
        text.stylize(BURST[resource][1])
    elif metric == "limits" and value > 100 and resource == "memory":
        text.append("!")
        text.stylize("bold red" if value >= SEVERE_MEMORY_LIMIT else "yellow")
    elif metric == "limits":
        text.stylize("dim")
    return text


def _fit(text: Text, width: int, align: str = "left") -> Text:
    text = text.copy()
    text.truncate(max(width, 0), overflow="ellipsis")
    text.align(align, max(width, 0))
    return text


def _raw_totals(totals: Totals, resource: str) -> str:
    scale, unit = Decimal(1), "cores"
    if resource == "memory":
        power, unit = (4, "Ti") if totals.allocatable >= 1024**4 else (3, "Gi")
        scale = Decimal(1024) ** power
    values = (totals.usage, totals.requests, totals.limits)
    shown = " | ".join("n/a" if value is None else f"{value / scale:.1f}" for value in values)
    return f"{shown} of {totals.allocatable / scale:.1f} {unit}"


def _header(snapshot: Snapshot, width: int, live: bool) -> list[Text]:
    lines = [
        Text.assemble(
            (snapshot.context, "bold"),
            f"{GAP}{len(snapshot.nodes)} nodes{GAP}pods: ",
            (f"{snapshot.pending} pending", "yellow" if snapshot.pending else ""),
            f", {snapshot.running} running, {snapshot.bound} bound{GAP}",
            (f"{snapshot.taken_at:%H:%M:%S}", "dim"),
        )
    ]
    rows = []
    for resource in RESOURCES:
        totals = snapshot.cluster(resource)
        parts = [
            Text.assemble(f"{label} ", _fit(percent(totals, resource, metric), 5, "right"))
            for label, metric in (("use", "usage"), ("req", "requests"), ("lim", "limits"))
        ]
        rows.append((resource, totals, Text(" | ").join(parts), _raw_totals(totals, resource)))
    figures = max(len(shares) + len(raw) for _, _, shares, raw in rows)
    bar_width = max(10, min(40, width - figures - 8))
    for resource, totals, shares, raw in rows:
        cluster_bar = bar(totals, resource, bar_width)
        lines.append(Text.assemble(f"{SHORT[resource]} ", cluster_bar, GAP, shares, GAP, (raw, "dim")))

    legend = [(USED, "used"), (SLACK, "requested, unused"), (BURST["cpu"], "cpu burst")]
    legend += [(BURST["memory"], "mem burst"), (FREE, "free")]
    lines.append(Text(GAP).join(Text.assemble(glyph, f" {name}") for glyph, name in legend))
    if live:
        lines[-1].append(f"{GAP}q to quit", "dim")

    covered = snapshot.nodes_with_usage
    if snapshot.metrics_error or (snapshot.nodes and not covered):
        reason = snapshot.metrics_error or "no node metrics returned"
        lines.append(Text(f"live usage unavailable, showing requests and limits: {reason}", "yellow"))
    elif covered < len(snapshot.nodes):
        lines.append(Text(f"live usage covers {covered} of {len(snapshot.nodes)} nodes", "yellow"))
    return lines


def _metadata(node: Node, extra_labels: Sequence[str]) -> tuple[Text, Text]:
    healthy = node.status == "Ready"
    status = (node.status, "green" if healthy else "yellow" if node.status.startswith("Ready") else "bold red")
    top = Text.assemble(f"{node.pods}/{node.pod_capacity} pods{GAP}", status)
    details = [node.label(INSTANCE_LABELS), node.label(ZONE_LABELS), node.capacity_type]
    details += [f"{key.rsplit('/', 1)[-1]}={node.labels.get(key, '-')}" for key in extra_labels]
    return top, Text(GAP.join(filter(None, details)), "dim")


def _display_names(nodes: Sequence[Node], available: int) -> list[str]:
    """Drop the domain when full names do not fit, as long as names stay unique."""
    full = [node.name for node in nodes]
    short = [name.split(".")[0] for name in full]
    fits = max(map(len, full), default=0) <= available
    return full if fits or len(set(short)) < len(short) else short


def sort_nodes(nodes: Sequence[Node], key: str) -> list[Node]:
    by_name = sorted(nodes, key=lambda node: node.name)
    if key == "name":
        return by_name
    prefix, metric = key.split("-")
    resource = {"cpu": "cpu", "mem": "memory"}[prefix]
    metric = {"use": "usage", "req": "requests", "lim": "limits"}[metric]

    def descending(node: Node) -> Decimal:
        value = node.totals[resource].percent(metric)
        return Decimal(1) if value is None else -value

    return sorted(by_name, key=descending)


def render(
    snapshot: Snapshot,
    width: int,
    height: int | None = None,
    sort: str = "name",
    extra_labels: Sequence[str] = (),
    error: str | None = None,
) -> Text:
    lines = _header(snapshot, width, live=height is not None)
    if error:
        lines.append(Text(f"refresh failed, showing last good data: {error}", "bold red"))

    nodes = sort_nodes(snapshot.nodes, sort)
    metadata = [_metadata(node, extra_labels) for node in nodes]
    meta_width = max((len(text) for pair in metadata for text in pair), default=0)
    fixed = len("cpu ") + NODE_BAR + len("USE / REQ") + 2 + len(" LIM ") + 4 * len(GAP)
    names = _display_names(nodes, width - fixed - meta_width)
    longest = max(map(len, names), default=0)
    name_width = min(longest, max(MIN_NAME, width - fixed - meta_width))
    meta_width = width - fixed - name_width

    def row(name: Text, label: str, graph: Text, shares: Text, limit: Text, meta: Text) -> Text:
        cells = (_fit(name, name_width), Text.assemble(label, " ", graph), _fit(shares, 11, "right"))
        return Text(GAP).join((*cells, _fit(limit, 5, "right"), _fit(meta, meta_width, "right")))

    blank = Text()
    heading = row(Text("NODE"), "   ", Text(" " * NODE_BAR), Text("USE / REQ"), Text("LIM"), blank)
    heading.stylize("bold")
    lines += [blank, heading]

    shown = len(nodes)
    if height is not None and len(lines) + 2 * shown > height:
        shown = max(0, (height - len(lines) - 1) // 2)
    for node, name, meta in list(zip(nodes, names, metadata))[:shown]:
        for resource, title, detail in zip(RESOURCES, (Text(name, "bold"), blank), meta):
            totals = node.totals[resource]
            use, req, lim = (percent(totals, resource, m) for m in ("usage", "requests", "limits"))
            shares = Text.assemble(use, " / ", _fit(req, 4, "right"))
            lines.append(row(title, SHORT[resource], bar(totals, resource, NODE_BAR), shares, lim, detail))
    if shown < len(nodes):
        lines.append(Text(f"{len(nodes) - shown} more nodes, enlarge the terminal or use --once", "dim"))

    # Error messages can be long, and a wrapped line would break the height calculation.
    for line in lines:
        line.truncate(width, overflow="ellipsis")
    return Text("\n", no_wrap=True).join(lines)
