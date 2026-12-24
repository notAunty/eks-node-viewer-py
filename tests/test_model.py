import unittest
from decimal import Decimal

from eks_node_viewer.model import build_snapshot, parse_top, pod_total
from eks_node_viewer.quantity import parse_quantity


def container(cpu=None, **extra):
    return {"resources": {"requests": {"cpu": cpu}} if cpu else {}, **extra}


class QuantityTest(unittest.TestCase):
    def test_units(self):
        cases = {
            "250m": "0.25", "1500000n": "0.0015", "2": "2", 3: "3", "0.5": "0.5", None: "0",
            "1Ki": "1024", "1.5Mi": "1572864", "2Gi": 2 * 1024**3, "1Ti": 1024**4,
            "1k": "1000", "5M": "5000000", "1e3": "1000", "1E": 10**18,
        }  # fmt: skip
        for raw, expected in cases.items():
            self.assertEqual(parse_quantity(raw), Decimal(expected), raw)

    def test_rejects_garbage(self):
        for raw in ("<unknown>", "", "5Qi", "1.2.3"):
            with self.assertRaises(ValueError):
                parse_quantity(raw)


class PodTotalTest(unittest.TestCase):
    def test_init_peak_sidecars_and_overhead(self):
        spec = {
            "initContainers": [container("200m", restartPolicy="Always"), container("1")],
            "containers": [container("300m"), container()],
        }
        self.assertEqual(pod_total(spec, "requests", "cpu"), Decimal("1.2"))
        spec["containers"].append(container("2"))
        spec["overhead"] = {"cpu": "100m"}
        self.assertEqual(pod_total(spec, "requests", "cpu"), Decimal("2.6"))
        self.assertEqual(pod_total(spec, "limits", "cpu"), 0)


class SnapshotTest(unittest.TestCase):
    def test_top_skips_unknown(self):
        top = "a 100m 5% 200Mi 10%\nb <unknown> <unknown> <unknown> <unknown>\n"
        self.assertEqual(list(parse_top(top)), ["a"])

    def test_pod_states_and_missing_usage(self):
        def pod(phase, node=None):
            spec = {"nodeName": node, "containers": [container("500m")]}
            return {"spec": spec, "status": {"phase": phase}}

        nodes = {"items": [{"metadata": {"name": "a"}, "status": {"allocatable": {"cpu": "2"}}}]}
        states = [("Running", "a"), ("Pending", "a"), ("Pending", None), ("Succeeded", "a"), ("Failed", "a")]
        snapshot = build_snapshot("test", nodes, {"items": [pod(*s) for s in states]}, None)
        self.assertEqual((snapshot.pending, snapshot.running, snapshot.bound), (2, 1, 2))
        self.assertEqual(snapshot.nodes[0].pods, 2)
        self.assertEqual(snapshot.nodes[0].totals["cpu"].percent("requests"), 50)
        self.assertIsNone(snapshot.cluster("cpu").percent("usage"))
