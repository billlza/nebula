"""Shared dependency-cycle primitive contracts."""

from __future__ import annotations

import sys
import unittest

from tools.universe_os_gap_analysis import adapter_validation, gate_registry_schema
from tools.universe_os_gap_analysis.dependency_graph import dependency_cycle


class DependencyGraphTests(unittest.TestCase):
    def test_deep_paths_do_not_depend_on_python_recursion_depth(self) -> None:
        nodes = [f"node-{i:06}" for i in range(sys.getrecursionlimit() + 256)]
        graph = {name: nodes[i + 1:i + 2] for i, name in enumerate(nodes)}
        self.assertEqual(dependency_cycle(graph), ())
        graph[nodes[-1]].append(nodes[-3])
        self.assertEqual(dependency_cycle(graph), (*nodes[-3:], nodes[-3]))

    def test_parent_resumes_after_child_and_selects_first_declared_cycle(self) -> None:
        def dependencies():
            yield "leaf"
            yield "other"
            yield "z"
            raise AssertionError("traversal did not stop at the first cycle")

        graph = {
            "a": dependencies(),
            "leaf": (),
            "other": ("leaf",),
            "z": ("leaf", "a", "z"),
        }
        self.assertEqual(dependency_cycle(graph), ("a", "z", "a"))

    def test_unknown_dependency_is_not_a_leaf(self) -> None:
        with self.assertRaisesRegex(KeyError, "absent"):
            dependency_cycle({"a": ("b",), "b": ("absent",)})

    def test_validation_boundaries_reuse_one_cycle_implementation(self) -> None:
        self.assertIs(adapter_validation.dependency_cycle, dependency_cycle)
        self.assertIs(gate_registry_schema.dependency_cycle, dependency_cycle)

    def test_cycle_selection_and_acyclic_result_are_deterministic(self) -> None:
        graph = {
            "b": ("c",),
            "c": ("b",),
            "a": ("a",),
        }
        self.assertEqual(dependency_cycle(graph), ("a", "a"))
        self.assertEqual(
            dependency_cycle({"a": ("b",), "b": ("c",), "c": ()}),
            (),
        )


if __name__ == "__main__":
    unittest.main()
