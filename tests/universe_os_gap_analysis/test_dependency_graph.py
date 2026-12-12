"""Shared dependency-cycle primitive contracts."""

from __future__ import annotations

import unittest

from tools.universe_os_gap_analysis import adapter_validation, gate_registry_schema
from tools.universe_os_gap_analysis.dependency_graph import dependency_cycle


class DependencyGraphTests(unittest.TestCase):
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
