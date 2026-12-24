import unittest
from decimal import Decimal

from eks_node_viewer.model import Node, Snapshot, Totals
from eks_node_viewer.render import bar, percent, render, sort_nodes


def totals(usage, requests, limits=0):
    return Totals(Decimal(100), Decimal(requests), Decimal(limits), None if usage is None else Decimal(usage))


class BarTest(unittest.TestCase):
    def test_layers(self):
        cases = [
            ((20, 50), "cpu", "██▒▒▒░░░░░"),
            ((50, 20), "cpu", "██▓▓▓░░░░░"),
            ((50, 20), "memory", "██!!!░░░░░"),
            ((None, 50), "memory", "▒▒▒▒▒░░░░░"),
            ((41, 40), "memory", "████!░░░░░"),
            ((130, 100), "memory", "█████████!"),
            ((0, 0), "cpu", "░░░░░░░░░░"),
        ]
        for values, resource, expected in cases:
            self.assertEqual(bar(totals(*values), resource, 10).plain, expected, (values, resource))

    def test_only_memory_overcommit_is_flagged(self):
        over = totals(0, 0, 135)
        self.assertEqual(percent(over, "memory", "limits").plain, "135%!")
        self.assertEqual(percent(over, "cpu", "limits").plain, "135%")


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.nodes = [Node(name) for name in ("a", "b", "c")]
        for node, usage in zip(self.nodes, (10, None, 90)):
            node.totals["memory"] = totals(usage, 50)

    def test_sort_puts_unknown_usage_last(self):
        self.assertEqual([n.name for n in sort_nodes(self.nodes, "mem-use")], ["c", "a", "b"])

    def test_fits_terminal(self):
        lines = render(Snapshot("test", self.nodes), 80, 11).plain.split("\n")
        self.assertLessEqual(len(lines), 11)
        self.assertLessEqual(max(map(len, lines)), 80)
        self.assertIn("more nodes", lines[-1])

    def test_missing_metrics_never_show_zero_usage(self):
        for node in self.nodes:
            node.totals["memory"].usage = None
        output = render(Snapshot("test", self.nodes, metrics_error="no metrics"), 140).plain
        self.assertIn("live usage unavailable", output)
        self.assertIn("use   n/a", output)
        self.assertNotIn("use    0%", output)
