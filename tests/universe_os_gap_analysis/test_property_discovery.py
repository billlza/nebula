"""Expose module-level property tests to :mod:`unittest` discovery.

The property suite uses pytest-style module functions because that is the
native shape expected by Hypothesis.  ``unittest`` imports those modules but
does not turn their functions into test cases.  This module is the single
adapter between those two conventions for the repository's existing CI
``unittest discover`` entry point.
"""

from __future__ import annotations

from collections.abc import Callable
from fnmatch import fnmatchcase
import importlib
import inspect
from pathlib import Path
from types import ModuleType
import unittest


_PROPERTY_MODULE_PATTERN = "test_property_*.py"
_EXPECTED_PROPERTY_MODULES = 23
_EXPECTED_PROPERTY_TESTS = 53


def _qualified_function_case(
    test_function: Callable[[], object],
    qualified_name: str,
) -> unittest.FunctionTestCase:
    """Build a function case without exposing a TestCase class to discovery."""

    class QualifiedFunctionTestCase(unittest.FunctionTestCase):
        def id(self) -> str:
            return qualified_name

        def __str__(self) -> str:
            return qualified_name

    return QualifiedFunctionTestCase(test_function)


def _property_module_paths() -> tuple[Path, ...]:
    bridge_path = Path(__file__).resolve()
    paths = tuple(
        path
        for path in sorted(bridge_path.parent.glob(_PROPERTY_MODULE_PATTERN))
        if path.resolve() != bridge_path
    )
    if len(paths) != _EXPECTED_PROPERTY_MODULES:
        raise RuntimeError(
            "property-test module inventory changed: "
            f"expected {_EXPECTED_PROPERTY_MODULES}, found {len(paths)}"
        )
    return paths


def _module_test_functions(
    module: ModuleType,
) -> tuple[tuple[str, Callable[[], object]], ...]:
    if hasattr(module, "load_tests"):
        raise RuntimeError(
            f"{module.__name__} defines load_tests; the property discovery bridge "
            "must remain the only unittest adapter"
        )

    functions: list[tuple[str, Callable[[], object]]] = []
    for binding_name, value in sorted(vars(module).items()):
        if not binding_name.startswith("test_"):
            continue
        if not inspect.isfunction(value) or value.__module__ != module.__name__:
            continue
        unwrapped = inspect.unwrap(value)
        if any(
            predicate(candidate)
            for candidate in (value, unwrapped)
            for predicate in (
                inspect.iscoroutinefunction,
                inspect.isgeneratorfunction,
                inspect.isasyncgenfunction,
            )
        ):
            raise TypeError(
                f"{module.__name__}.{binding_name} is async or a generator and "
                "cannot be run by "
                "unittest.FunctionTestCase"
            )
        try:
            inspect.signature(value).bind()
        except TypeError as error:
            raise TypeError(
                f"{module.__name__}.{binding_name} cannot be called without "
                "arguments"
            ) from error
        functions.append((binding_name, value))

    if not functions:
        raise RuntimeError(f"{module.__name__} contains no module-level property tests")
    return tuple(functions)


def _matches_name(loader: unittest.TestLoader, qualified_name: str) -> bool:
    patterns = loader.testNamePatterns
    return patterns is None or any(
        fnmatchcase(qualified_name, pattern) for pattern in patterns
    )


def load_tests(
    loader: unittest.TestLoader,
    standard_tests: unittest.TestSuite,
    pattern: str | None,
) -> unittest.TestSuite:
    """Load every sibling property function exactly once, in stable order."""

    del pattern
    if not __package__:
        raise RuntimeError(
            "property discovery must import this module through its package"
        )

    cases: list[unittest.FunctionTestCase] = []
    collected_ids: set[str] = set()
    collected_count = 0
    for module_path in _property_module_paths():
        module = importlib.import_module(f".{module_path.stem}", package=__package__)
        imported_path = Path(module.__file__).resolve() if module.__file__ else None
        if imported_path != module_path.resolve():
            raise RuntimeError(
                f"{module.__name__} resolved to {imported_path}, expected "
                f"{module_path.resolve()}"
            )
        for binding_name, test_function in _module_test_functions(module):
            qualified_name = f"{module.__name__}.{binding_name}"
            if qualified_name in collected_ids:
                raise RuntimeError(f"duplicate property-test id: {qualified_name}")
            collected_ids.add(qualified_name)
            collected_count += 1
            if _matches_name(loader, qualified_name):
                cases.append(_qualified_function_case(test_function, qualified_name))

    if collected_count != _EXPECTED_PROPERTY_TESTS:
        raise RuntimeError(
            "property-test function inventory changed: "
            f"expected {_EXPECTED_PROPERTY_TESTS}, found {collected_count}"
        )

    return loader.suiteClass((standard_tests, *cases))
