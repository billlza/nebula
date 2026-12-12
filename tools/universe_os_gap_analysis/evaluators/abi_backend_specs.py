"""Closed evidence-matching specifications for ABI/backend evaluation."""

from __future__ import annotations

from ..identifiers import StableId

# Detection scans the lower-cased claim key and claim text. Plain substring
# matching is deliberate: the vocabulary is closed, deterministic, and keeps
# each freestanding ABI scope distinct from the hosted C ABI surface.
HOSTED_C_ABI_MARKERS: tuple[str, ...] = (
    "hosted c abi",
    "c abi",
    "c-abi",
    'extern "c"',
    "extern c",
    "export c abi",
    "exported c abi",
    "calling convention",
    "symbol rule",
    "symbol naming",
    "aggregate layout",
    "enum layout",
    "cross-language fixture",
    "cross language fixture",
    "interop_c_abi",
    "abi_layout",
)

COMPILER_ABI_MARKERS: tuple[str, ...] = (
    "compiler abi",
    "compiler-abi",
    "freestanding compiler abi",
    "internal compiler abi",
)
RUNTIME_ABI_MARKERS: tuple[str, ...] = ("runtime abi", "runtime-abi")
BOOT_ABI_MARKERS: tuple[str, ...] = ("boot abi", "boot-abi")
SYSCALL_ABI_MARKERS: tuple[str, ...] = (
    "syscall abi",
    "syscall-abi",
    "system call abi",
    "system-call abi",
)
DRIVER_ABI_MARKERS: tuple[str, ...] = ("driver abi", "driver-abi")
PACKAGE_ABI_MARKERS: tuple[str, ...] = ("package abi", "package-abi")

FRONTEND_MARKERS: tuple[str, ...] = (
    "frontend",
    "front-end",
    "parser",
    "typechecker",
    "type checker",
    "lexer",
    "typed ast",
    "abstract syntax tree",
)
NIR_CFG_MARKERS: tuple[str, ...] = (
    "nir",
    "control flow graph",
    "control-flow graph",
    "cfg lowering",
    "basic block",
)
ANALYSES_MARKERS: tuple[str, ...] = (
    "analysis pass",
    "analyses",
    "dataflow analysis",
    "data-flow analysis",
    "borrow analysis",
    "exclusivity analysis",
)
OPTIMIZATION_MARKERS: tuple[str, ...] = (
    "optimization",
    "optimisation",
    "optimizer",
    "inlining pass",
    "constant folding",
)
INCREMENTAL_MARKERS: tuple[str, ...] = (
    "incremental compilation",
    "incremental build",
    "incremental rebuild",
)
DEBUG_INFO_MARKERS: tuple[str, ...] = (
    "debug info",
    "debug information",
    "debuginfo",
    "dwarf",
    "source-level debug",
)
NATIVE_CODEGEN_MARKERS: tuple[str, ...] = (
    "native code generation",
    "native codegen",
    "native backend",
    "direct backend",
    "machine code emission",
    "instruction selection",
)
ASSEMBLER_MARKERS: tuple[str, ...] = (
    "assembler integration",
    "assembler",
    "assembly emission",
    "emit assembly",
)
LINKER_MARKERS: tuple[str, ...] = (
    "linker integration",
    "linker",
    "linking stage",
    "link step",
)
BOOTSTRAP_MARKERS: tuple[str, ...] = (
    "bootstrap reproducibility",
    "self-hosting",
    "self host",
    "self-host",
    "compiler bootstrap",
    "independent bootstrap",
)

GENERATED_CPP_MARKERS: tuple[str, ...] = (
    "generated c++",
    "generated cpp",
    "c++23",
    "cpp emitter",
    "c++ emitter",
    "transpile",
    "transpiler",
    "-> c++",
    "to c++",
)
EXTERNAL_CLANG_MARKERS: tuple[str, ...] = (
    "external clang",
    "clang++",
    "host compiler",
    "host c++ compiler",
    "host toolchain",
    "external host compiler",
)
INVENTORY_COMPLETE_MARKERS: tuple[str, ...] = (
    "dependency inventory complete",
    "complete dependency inventory",
    "complete production dependency inventory",
    "production dependency inventory is complete",
)
ACCEPTED_BOOTSTRAP_MARKERS: tuple[str, ...] = (
    "accepted independent bootstrap",
    "independent bootstrap path",
    "independent bootstrap accepted",
    "reproducible independent bootstrap",
)
PRIMITIVE_OBJECT_MARKERS: tuple[str, ...] = (
    "primitive freestanding",
    "primitive object",
    "et_rel",
    "relocatable object",
    "relocatable-object",
    "freestanding object",
)

PARENT_T1 = StableId("capability-t1-language-platform")
PARENT_T2 = StableId("capability-t2-freestanding-substrate")
PARENT_T3 = StableId("capability-t3-kernel-foundation")
PIPELINE_BOOTSTRAP = StableId("capability-pipeline-bootstrap")
LOW_LEVEL_PRIMITIVES = StableId("capability-hardware-lowlevel-primitives")


__all__ = [
    "ACCEPTED_BOOTSTRAP_MARKERS",
    "ANALYSES_MARKERS",
    "ASSEMBLER_MARKERS",
    "BOOTSTRAP_MARKERS",
    "BOOT_ABI_MARKERS",
    "COMPILER_ABI_MARKERS",
    "DEBUG_INFO_MARKERS",
    "DRIVER_ABI_MARKERS",
    "EXTERNAL_CLANG_MARKERS",
    "FRONTEND_MARKERS",
    "GENERATED_CPP_MARKERS",
    "HOSTED_C_ABI_MARKERS",
    "INCREMENTAL_MARKERS",
    "INVENTORY_COMPLETE_MARKERS",
    "LINKER_MARKERS",
    "LOW_LEVEL_PRIMITIVES",
    "NATIVE_CODEGEN_MARKERS",
    "NIR_CFG_MARKERS",
    "OPTIMIZATION_MARKERS",
    "PACKAGE_ABI_MARKERS",
    "PARENT_T1",
    "PARENT_T2",
    "PARENT_T3",
    "PIPELINE_BOOTSTRAP",
    "PRIMITIVE_OBJECT_MARKERS",
    "RUNTIME_ABI_MARKERS",
    "SYSCALL_ABI_MARKERS",
]
