"""Facade identity, exact-output, and fail-closed regression tests."""

from __future__ import annotations

import hashlib
import pickle
import tempfile
import unittest
from pathlib import Path

from tools.universe_os_gap_analysis import final_validation as facade
from tools.universe_os_gap_analysis import final_validation_contract as contract
from tools.universe_os_gap_analysis.serialization import stable_json_dumps


_VALID_RESULT_SHA256 = (
    "84c9919bc12ec5e098dca025b13d4d924a37118c8702c37416be5387f1e1b74e"
)
_MISSING_RESULT_SHA256 = (
    "fe0bfeaa9dd795c04ddb9bc078955b5df8c817ba2d8ab0509e10555c49348721"
)


def _artifacts_dir() -> Path:
    return (
        Path(__file__).resolve().parents[2]
        / "tools"
        / "universe_os_gap_analysis"
        / "artifacts"
    )


def _digest(value: object) -> str:
    return hashlib.sha256(stable_json_dumps(value).encode()).hexdigest()


class FinalValidationFacadeTests(unittest.TestCase):
    def test_public_types_and_constants_are_contract_aliases(self) -> None:
        self.assertIs(facade.FinalFinding, contract.FinalFinding)
        self.assertIs(facade.FinalValidationResult, contract.FinalValidationResult)
        self.assertIs(facade.REQUIRED_ARTIFACTS, contract.REQUIRED_ARTIFACTS)
        facade_codes = {
            name for name in facade.__all__ if name.startswith("FV_")
        }
        contract_codes = {
            name for name in contract.__all__ if name.startswith("FV_")
        }
        self.assertEqual(facade_codes, contract_codes)
        for name in facade_codes:
            self.assertIs(getattr(facade, name), getattr(contract, name))

    def test_public_type_metadata_and_pickle_path_remain_stable(self) -> None:
        self.assertEqual(
            facade.FinalFinding.__module__,
            "tools.universe_os_gap_analysis.final_validation",
        )
        self.assertEqual(
            facade.FinalValidationResult.__module__,
            "tools.universe_os_gap_analysis.final_validation",
        )
        finding = facade.FinalFinding(
            code=facade.FV_ARTIFACT_CORRUPT,
            requirement_refs=("14.1",),
            object_refs=("assessment.json",),
            detail="fixture",
        )
        self.assertEqual(pickle.loads(pickle.dumps(finding)), finding)

    def test_valid_artifact_result_is_byte_equivalent_to_pre_split_output(self) -> None:
        result = facade.validate_final_report(_artifacts_dir())
        self.assertTrue(result.valid)
        self.assertEqual(result.findings, ())
        self.assertEqual(_digest(result), _VALID_RESULT_SHA256)

    def test_missing_set_preserves_order_references_and_exact_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result = facade.validate_final_report(directory)
        self.assertFalse(result.valid)
        self.assertEqual(len(result.findings), len(facade.REQUIRED_ARTIFACTS))
        self.assertEqual(
            tuple(finding.object_refs[0] for finding in result.findings),
            tuple(sorted(facade.REQUIRED_ARTIFACTS)),
        )
        self.assertTrue(
            all(
                finding.code == facade.FV_ARTIFACT_MISSING
                and finding.requirement_refs == ("14.1",)
                for finding in result.findings
            )
        )
        self.assertEqual(_digest(result), _MISSING_RESULT_SHA256)

    def test_invalid_path_type_and_empty_finding_code_still_raise(self) -> None:
        with self.assertRaises(TypeError):
            facade.validate_final_report(object())  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValueError, "finding code must"):
            facade.FinalFinding(code="", requirement_refs=("14.1",))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
