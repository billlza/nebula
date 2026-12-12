"""Facade, pickle, stable-output, and fail-closed roadmap regressions."""

from __future__ import annotations

import hashlib
import pickle
import unittest

from tools.universe_os_gap_analysis import roadmap as facade
from tools.universe_os_gap_analysis import roadmap_graph, roadmap_ranking, roadmap_types
from tools.universe_os_gap_analysis.serialization import stable_json_dumps


_EXPECTED_HASHES = {
    "roadmap": "67c7c20241186ec19171a30c12b0b7edf5b96ccfe039e6c7e2b53114f570b285",
    "path": "531fbadf387ff33872209f1429c886a2b73d7279f90633e9b06a949686ba95e4",
    "frontier": "9ed2eee21dc1a3f50c7f6c6a62b2f270613ed2f89811f1faf01c22cf9e2ce16a",
    "facts": "cc1f78b86b58ebfccc6aecc9cc0e3ba35475b9c043cb7aee1278c8b9027aae76",
    "recommendations": "d6be131593f54767cb5046bda3050f43914dac94c445741560e1722e3ccad163",
}


def _hash(value: object) -> str:
    return hashlib.sha256(stable_json_dumps(value).encode()).hexdigest()


def _workstream(
    workstream_id: str, *, depends_on: tuple[str, ...] = ()
) -> facade.RoadmapWorkstream:
    return facade.RoadmapWorkstream(
        id=workstream_id,
        title=workstream_id,
        lane=facade.RoadmapLane.PRE_KERNEL,
        depends_on=depends_on,
        observed_fact=f"Observed {workstream_id}.",
        recommendation=f"Recommend {workstream_id}.",
    )


class RoadmapFacadeTests(unittest.TestCase):
    def test_public_objects_are_internal_aliases(self) -> None:
        self.assertIs(facade.RoadmapError, roadmap_types.RoadmapError)
        self.assertIs(facade.RoadmapLane, roadmap_types.RoadmapLane)
        self.assertIs(facade.RoadmapWorkstream, roadmap_types.RoadmapWorkstream)
        self.assertIs(facade.GapRanking, roadmap_ranking.GapRanking)
        self.assertIs(facade.gap_priority_key, roadmap_ranking.gap_priority_key)
        self.assertIs(facade.rank_gaps, roadmap_ranking.rank_gaps)
        self.assertIs(facade.rank_gap_register, roadmap_ranking.rank_gap_register)
        self.assertIs(facade.ParallelRoadmap, roadmap_graph.ParallelRoadmap)
        self.assertIs(
            facade.build_parallel_roadmap,
            roadmap_graph.build_parallel_roadmap,
        )
        self.assertIs(
            facade.NON_AGGREGATE_STATEMENT,
            roadmap_types.NON_AGGREGATE_STATEMENT,
        )
        self.assertIs(
            facade.PRIORITY_DIMENSIONS,
            roadmap_ranking.PRIORITY_DIMENSIONS,
        )

    def test_public_module_and_pickle_paths_remain_stable(self) -> None:
        expected_module = "tools.universe_os_gap_analysis.roadmap"
        public_objects = (
            facade.RoadmapError,
            facade.RoadmapLane,
            facade.RoadmapWorkstream,
            facade.GapRanking,
            facade.ParallelRoadmap,
            facade.gap_priority_key,
            facade.rank_gaps,
            facade.rank_gap_register,
            facade.build_parallel_roadmap,
        )
        self.assertTrue(
            all(item.__module__ == expected_module for item in public_objects)
        )
        self.assertIs(
            pickle.loads(pickle.dumps(facade.build_parallel_roadmap)),
            facade.build_parallel_roadmap,
        )
        roadmap = facade.build_parallel_roadmap()
        self.assertEqual(pickle.loads(pickle.dumps(roadmap)), roadmap)

    def test_canonical_outputs_are_byte_equivalent_to_pre_split_values(self) -> None:
        roadmap = facade.build_parallel_roadmap()
        actual = {
            "roadmap": _hash(roadmap),
            "path": _hash(roadmap.dependency_ordered_path()),
            "frontier": _hash(roadmap.gate_frontier()),
            "facts": _hash(roadmap.observed_facts()),
            "recommendations": _hash(roadmap.recommendations()),
        }
        self.assertEqual(actual, _EXPECTED_HASHES)

    def test_fact_and_recommendation_projections_remain_separate(self) -> None:
        roadmap = facade.build_parallel_roadmap()
        for workstream_id, fact in roadmap.observed_facts():
            workstream = roadmap.workstream(str(workstream_id))
            self.assertEqual(fact, workstream.observed_fact)
            self.assertNotEqual(fact, workstream.recommendation)
        for workstream_id, recommendation in roadmap.recommendations():
            workstream = roadmap.workstream(str(workstream_id))
            self.assertEqual(recommendation, workstream.recommendation)
            self.assertNotEqual(recommendation, workstream.observed_fact)

    def test_dag_and_frontier_errors_preserve_codes_and_sorted_refs(self) -> None:
        duplicate = _workstream("duplicate")
        with self.assertRaises(facade.RoadmapError) as captured:
            facade.build_parallel_roadmap((duplicate, duplicate))
        self.assertEqual(captured.exception.code, facade.RMP_DUPLICATE_WORKSTREAM)
        self.assertEqual(captured.exception.object_refs, ("duplicate",))

        roadmap = facade.build_parallel_roadmap()
        with self.assertRaises(facade.RoadmapError) as captured:
            roadmap.gate_frontier(("z-unknown", "a-unknown"))
        self.assertEqual(captured.exception.code, facade.RMP_UNKNOWN_WORKSTREAM)
        self.assertEqual(
            captured.exception.object_refs, ("a-unknown", "z-unknown")
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
