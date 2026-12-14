"""Cross-facade compatibility contract for split gap-analysis modules."""

from __future__ import annotations

import importlib
import inspect
import pickle
import typing
import unittest
from types import FunctionType

from tests.universe_os_gap_analysis.legacy_public_surface_manifest import (
    FUNCTION_SIGNATURES,
    LEGACY_IMPORTED_BINDINGS,
    LEGACY_MODULE_BINDINGS,
    LEGACY_PUBLIC_NAMES,
    PACKAGE,
    PRIVATE_FACADE_NAMES,
    SURFACES,
)
from tools.universe_os_gap_analysis.execution import ExecutionPolicy
from tools.universe_os_gap_analysis.public_api_compat import bind_public_function


def _defined_functions(model_type: type) -> tuple[FunctionType, ...]:
    functions: list[FunctionType] = []
    for member in vars(model_type).values():
        if isinstance(member, (classmethod, staticmethod)):
            candidates = (member.__func__,)
        elif isinstance(member, property):
            candidates = tuple(
                candidate
                for candidate in (member.fget, member.fset, member.fdel)
                if candidate is not None
            )
        else:
            candidates = (member,)
        functions.extend(
            candidate
            for candidate in candidates
            if isinstance(candidate, FunctionType)
            and candidate.__qualname__.startswith(f"{model_type.__qualname__}.")
        )
    return tuple(functions)


class LegacyPublicSurfaceTests(unittest.TestCase):
    def test_binding_a_callable_instance_cannot_change_its_identity(self) -> None:
        class Renderer:
            def __call__(self) -> str:
                return "value"

        renderer = Renderer()
        with self.assertRaisesRegex(TypeError, "only Python functions"):
            bind_public_function(renderer, "other.facade")
        self.assertNotIn("__module__", vars(renderer))
        self.assertEqual(renderer(), "value")

    def test_frozen_legacy_names_have_no_missing_or_extra_bindings(self) -> None:
        for module_name, expected_names in LEGACY_PUBLIC_NAMES.items():
            facade = importlib.import_module(module_name)
            actual_names = {
                name for name in dir(facade) if not name.startswith("_")
            }
            with self.subTest(module=module_name):
                self.assertEqual(actual_names, expected_names)
                self.assertCountEqual(facade.__all__, expected_names)

    def test_legacy_imported_bindings_remain_the_exact_provider_objects(self) -> None:
        for facade_name, provider_name, names in LEGACY_IMPORTED_BINDINGS:
            facade = importlib.import_module(facade_name)
            provider = importlib.import_module(provider_name)
            for name in names:
                with self.subTest(module=facade_name, name=name):
                    self.assertIs(getattr(facade, name), getattr(provider, name))

    def test_legacy_module_bindings_remain_reachable(self) -> None:
        for facade_name, module_names in LEGACY_MODULE_BINDINGS.items():
            facade = importlib.import_module(facade_name)
            for module_name in module_names:
                with self.subTest(module=facade_name, name=module_name):
                    self.assertIs(
                        getattr(facade, module_name),
                        importlib.import_module(module_name),
                    )

    def test_typing_exports_keep_provider_and_wildcard_membership(self) -> None:
        # These aliases are observable through direct imports and type inspection.
        # A collections.abc class with the same name is a different object.
        names_by_module = {
            "adapters": ("Iterable", "Mapping"),
            "catalog": ("Iterable",),
            "evidence": ("Iterable", "Mapping"),
            "final_validation": ("Iterable", "Mapping", "Sequence"),
            "markdown_renderer": ("Iterable",),
            "models": ("Iterable",),
            "roadmap": ("Iterable", "Mapping"),
            "evaluators.application_ecosystem_release": ("Iterable", "Mapping"),
            "evaluators.boot": ("Iterable", "Mapping"),
            "evaluators.kernel_hardware_driver": ("Iterable", "Mapping"),
            "evaluators.memory_concurrency_safety": ("Iterable", "Mapping"),
            "evaluators.preview_security_obligations": ("Iterable", "Mapping"),
            "evaluators.runtime_library_package": ("Iterable", "Mapping"),
        }
        direct_only = {"adapters", "evidence", "final_validation", "roadmap"}
        for suffix, names in names_by_module.items():
            facade = importlib.import_module(f"{PACKAGE}.{suffix}")
            exports = getattr(facade, "__all__", vars(facade))
            for name in names:
                with self.subTest(module=suffix, name=name):
                    self.assertIs(getattr(facade, name), getattr(typing, name))
                    self.assertEqual(name in exports, suffix not in direct_only)

    def test_facades_reexport_the_exact_implementation_objects(self) -> None:
        for facade_name, implementation_name, names in SURFACES:
            facade = importlib.import_module(facade_name)
            implementation = importlib.import_module(implementation_name)
            for name in names:
                with self.subTest(module=facade_name, name=name):
                    self.assertIs(getattr(facade, name), getattr(implementation, name))

    def test_public_types_functions_and_methods_keep_historical_modules(self) -> None:
        for facade_name, _, names in SURFACES:
            facade = importlib.import_module(facade_name)
            for name in names:
                public_object = getattr(facade, name)
                with self.subTest(module=facade_name, name=name):
                    self.assertTrue(
                        inspect.isclass(public_object)
                        or inspect.isfunction(public_object)
                    )
                    self.assertEqual(public_object.__module__, facade_name)
                    if inspect.isclass(public_object):
                        for method in _defined_functions(public_object):
                            self.assertEqual(method.__module__, facade_name)

    def test_old_and_new_pickle_paths_resolve_to_the_same_objects(self) -> None:
        for facade_name, _, names in SURFACES:
            facade = importlib.import_module(facade_name)
            for name in names:
                public_object = getattr(facade, name)
                with self.subTest(module=facade_name, name=name):
                    historical_pickle = f"c{facade_name}\n{name}\n.".encode("ascii")
                    self.assertIs(pickle.loads(historical_pickle), public_object)
                    for protocol in (4, 5):
                        self.assertIs(
                            pickle.loads(pickle.dumps(public_object, protocol=protocol)),
                            public_object,
                        )

    def test_moved_function_signatures_match_the_legacy_contract(self) -> None:
        for (module_name, name), expected in FUNCTION_SIGNATURES.items():
            function = getattr(importlib.import_module(module_name), name)
            with self.subTest(module=module_name, name=name):
                self.assertTrue(inspect.isfunction(function))
                self.assertEqual(str(inspect.signature(function)), expected)

    def test_read_only_policy_remains_a_zero_argument_factory(self) -> None:
        pipeline = importlib.import_module(f"{PACKAGE}.pipeline")
        policy = pipeline.read_only_execution_policy()
        self.assertEqual(policy, ExecutionPolicy())
        self.assertFalse(policy.enabled)
        self.assertEqual(policy.commands, ())
        with self.assertRaises(TypeError):
            pipeline.read_only_execution_policy(enabled=True)

    def test_adapter_restores_only_the_two_historical_registry_types(self) -> None:
        adapters = importlib.import_module(f"{PACKAGE}.adapters")
        self.assertIn("GateDefinition", adapters.__all__)
        self.assertIn("SourceDocumentMapping", adapters.__all__)
        for new_registry_type in (
            "CurrentDirectEvidenceBinding",
            "DomainGateMapping",
            "ParsedGateRegistry",
        ):
            self.assertNotIn(new_registry_type, adapters.__all__)

    def test_internal_split_helpers_are_not_new_facade_exports(self) -> None:
        for module_name, names in PRIVATE_FACADE_NAMES.items():
            facade = importlib.import_module(module_name)
            for name in names:
                with self.subTest(module=module_name, name=name):
                    self.assertFalse(hasattr(facade, name))


if __name__ == "__main__":
    unittest.main()
