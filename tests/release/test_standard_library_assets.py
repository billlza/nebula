"""Exercise the real CMake sync against a disposable library and build tree."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SYNC = Path(__file__).resolve().parents[2] / "cmake" / "SyncStandardLibrary.cmake"


class StandardLibraryAssetsTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="nebula std ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "std"
        self.stage = self.root / "generated/std"
        self.script = self.root / "cmake" / SYNC.name
        self.script.parent.mkdir()
        shutil.copyfile(SYNC, self.script)
        helper = SYNC.with_name("StableBuildInput.cmake")
        shutil.copyfile(helper, self.script.with_name(helper.name))
        self.source.mkdir()
        (self.source / "stable.nb").write_bytes(b"one\n")
        (self.source / "retire.nb").write_bytes(b"retired\n")
        self.sync()

    def sync(self) -> None:
        subprocess.run(
            ["cmake", "-P", self.script], cwd=self.root, timeout=30, check=True
        )

    def expect_sync_error(self, diagnostic: str) -> None:
        result = subprocess.run(
            ["cmake", "-P", self.script],
            cwd=self.root,
            timeout=30,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(diagnostic, result.stderr)

    def test_noop_repair_same_size_edits_and_membership(self) -> None:
        stable = self.stage / "stable.nb"
        source = self.source / "stable.nb"
        os.utime(stable, (1_600_000_000, 1_600_000_000))
        expected = stable.stat()
        (self.source / "retire.nb").unlink()
        (self.source / "nested").mkdir()
        (self.source / "nested/new.nb").write_bytes(b"new\n")
        self.sync()
        self.assertFalse((self.stage / "retire.nb").exists())
        self.assertEqual(b"new\n", (self.stage / "nested/new.nb").read_bytes())
        self.assertEqual(expected.st_ino, stable.stat().st_ino)
        self.assertEqual(expected.st_mtime_ns, stable.stat().st_mtime_ns)
        self.assertEqual(expected.st_ctime_ns, stable.stat().st_ctime_ns)
        source.write_bytes(b"two\n")
        os.utime(source, ns=(expected.st_atime_ns, expected.st_mtime_ns))
        self.sync()
        self.assertEqual(b"two\n", stable.read_bytes())
        stable.unlink()
        self.sync()
        self.assertEqual(b"two\n", stable.read_bytes())

    def test_missing_source_fails_without_removing_last_snapshot(self) -> None:
        self.source.rename(self.root / "offline")
        self.expect_sync_error("No standard library modules")
        self.assertEqual(b"one\n", (self.stage / "stable.nb").read_bytes())

    def test_staging_conflicts_are_reported_without_writing_through_them(self) -> None:
        target = self.stage / "stable.nb"
        target.unlink()
        target.mkdir()
        sentinel = target / "other"
        sentinel.write_bytes(b"keep")
        self.expect_sync_error("Expected a file")
        self.assertEqual(b"keep", sentinel.read_bytes())
        if os.name != "nt":
            link = self.stage / "alias.nb"
            link.symlink_to(sentinel)
            self.expect_sync_error("Unexpected link")
            self.assertEqual(b"keep", sentinel.read_bytes())

    def test_header_reconfigure_preserves_identity_and_tracks_input_changes(
        self,
    ) -> None:
        build = self.root / "build"
        header = self.root / "source.hpp"
        template = self.root / "version.hpp.in"
        header.write_bytes(b"one\n")
        template.write_bytes(b"version=@VERSION@\n")
        (self.root / "CMakeLists.txt").write_text(
            """cmake_minimum_required(VERSION 3.20)
project(StableInputs NONE)
include(cmake/StableBuildInput.cmake)
nebula_copy_build_input("${CMAKE_CURRENT_SOURCE_DIR}/source.hpp" "${CMAKE_CURRENT_BINARY_DIR}/source.hpp")
nebula_configure_header("${CMAKE_CURRENT_SOURCE_DIR}/version.hpp.in" "${CMAKE_CURRENT_BINARY_DIR}/version.hpp")
add_custom_target(consumer ALL COMMAND "${CMAKE_COMMAND}" -E echo "configured" VERBATIM)
""",
            encoding="utf-8",
        )

        def configure(version: int) -> None:
            subprocess.run(
                ["cmake", "-S", self.root, "-B", build, f"-DVERSION={version}"],
                check=True,
                timeout=30,
            )

        configure(1)
        staged = build / "source.hpp"
        rendered = build / "version.hpp"
        original = [path.stat().st_ctime_ns for path in (staged, rendered)]
        configure(1)
        self.assertEqual(
            original, [path.stat().st_ctime_ns for path in (staged, rendered)]
        )
        self.assertEqual(b"version=1", rendered.read_bytes().strip())
        header.write_bytes(b"two\n")
        subprocess.run(["cmake", "--build", build], check=True, timeout=30)
        self.assertEqual(b"two\n", staged.read_bytes())
        configure(2)
        self.assertEqual(b"version=2", rendered.read_bytes().strip())
        staged.unlink()
        subprocess.run(["cmake", "--build", build], check=True, timeout=30)
        self.assertEqual(header.read_bytes(), staged.read_bytes())

    def header_project(self) -> tuple[Path, Path]:
        build = self.root / "existing build"
        headers = self.root / "headers"
        headers.mkdir()
        (headers / "keep.hpp").write_bytes(b"retained\n")
        (self.root / "CMakeLists.txt").write_text(
            """cmake_minimum_required(VERSION 3.20)
project(HeaderMembership NONE)
include(cmake/StableBuildInput.cmake)
set(NEBULA_GENERATED_INCLUDE_DIR "${CMAKE_CURRENT_BINARY_DIR}/generated/include")
set(root "${CMAKE_CURRENT_SOURCE_DIR}/headers")
file(GLOB_RECURSE sources CONFIGURE_DEPENDS RELATIVE "${root}" "${root}/*.hpp")
foreach(header IN LISTS sources)
  nebula_copy_build_input("${root}/${header}" "${NEBULA_GENERATED_INCLUDE_DIR}/${header}")
endforeach()
""",
            encoding="utf-8",
        )
        return headers, build

    def configure_headers(self, build: Path) -> None:
        subprocess.run(
            ["cmake", "-S", self.root, "-B", build], check=True, timeout=30
        )

    def test_moves_retire_only_previously_staged_headers(self) -> None:
        headers, build = self.header_project()
        include = build / "generated/include"
        (headers / "codegen").mkdir(parents=True)
        (headers / "nir").mkdir()
        old = headers / "codegen/uses.hpp"
        new = headers / "nir/uses.hpp"
        old.write_bytes(b"original\n")
        self.configure_headers(build)
        keep = include / "keep.hpp"
        staged = include / "codegen/uses.hpp"
        self.assertEqual(staged.read_bytes(), b"original\n")
        original = keep.stat()
        other = include / "codegen/extra.hpp"
        other.write_bytes(b"unmanaged header\n")
        old.rename(new)
        new.write_bytes(b"moved\n")
        subprocess.run(
            ["cmake", "--build", build, "--target", "nebula-sync-headers"],
            check=True,
            timeout=60,
        )
        self.assertFalse(staged.exists())
        self.assertEqual(other.read_bytes(), b"unmanaged header\n")
        self.assertEqual((include / "nir/uses.hpp").read_bytes(), b"moved\n")
        self.assertEqual(keep.stat().st_ino, original.st_ino)
        self.assertEqual(keep.stat().st_ctime_ns, original.st_ctime_ns)
        new.unlink()
        self.configure_headers(build)
        self.assertFalse((include / "nir/uses.hpp").exists())
        self.assertEqual(other.read_bytes(), b"unmanaged header\n")
        self.assertEqual(keep.read_bytes(), b"retained\n")

    def test_conflicting_retirement_keeps_previous_files_and_index(self) -> None:
        headers, build = self.header_project()
        include = build / "generated/include"
        index = build / "CMakeFiles/nebula-headers.txt"
        for name in ("first.hpp", "last.hpp"):
            (headers / name).write_bytes(b"staged\n")
        self.configure_headers(build)
        previous = index.read_bytes()
        for name in ("first.hpp", "last.hpp"):
            (headers / name).unlink()
        conflict = include / "last.hpp"
        conflict.unlink()
        conflict.mkdir()
        sentinel = conflict / "data"
        sentinel.write_bytes(b"preserve\n")

        result = subprocess.run(
            ["cmake", "-S", self.root, "-B", build],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Expected a file at retired build input", result.stderr)
        self.assertEqual(sentinel.read_bytes(), b"preserve\n")
        self.assertEqual((include / "first.hpp").read_bytes(), b"staged\n")
        self.assertEqual(index.read_bytes(), previous)

        sentinel.unlink()
        conflict.rmdir()
        self.configure_headers(build)
        self.assertFalse((include / "first.hpp").exists())
        self.assertEqual((include / "keep.hpp").read_bytes(), b"retained\n")

    def test_compiled_consumer_observes_equal_timestamp_edits(self) -> None:
        build = self.root / "consumer build"
        header = self.root / "answer.hpp"
        staged = build / "include/answer.hpp"
        # Keep a real translation unit beside its source header. A quoted
        # sibling include bypasses the staged copy even after it is refreshed.
        cli = self.root / "cli"
        cli.mkdir()
        cli_source = SYNC.parents[1] / "cli"
        shutil.copyfile(cli_source / "log_value.cpp", cli / "log_value.cpp")
        log_header = cli / "log_value.hpp"
        declarations = (cli_source / log_header.name).read_bytes()

        def write_headers(value: int) -> None:
            header.write_bytes(f"#define ANSWER {value}\n".encode())
            log_header.write_bytes(
                declarations + f"\nint log_header_value() {{ return {value}; }}\n".encode()
            )

        write_headers(1)
        timestamps = {path: path.stat() for path in (header, log_header)}
        (self.root / "main.cpp").write_text(
            "#include <answer.hpp>\n#include <cstdio>\n"
            "int log_header_value();\n"
            'int main() { return std::printf("answer=%d log=%d\\n", ANSWER, log_header_value()) < 0; }\n',
            encoding="utf-8",
        )
        (self.root / "CMakeLists.txt").write_text(
            """cmake_minimum_required(VERSION 3.20)
project(StagedConsumer CXX)
if(NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release)
endif()
include(cmake/StableBuildInput.cmake)
nebula_copy_build_input("${CMAKE_CURRENT_SOURCE_DIR}/answer.hpp" "${CMAKE_CURRENT_BINARY_DIR}/include/answer.hpp")
nebula_copy_build_input("${CMAKE_CURRENT_SOURCE_DIR}/cli/log_value.hpp" "${CMAKE_CURRENT_BINARY_DIR}/include/cli/log_value.hpp")
add_executable(view main.cpp cli/log_value.cpp)
target_compile_features(view PRIVATE cxx_std_17)
set_target_properties(view PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/linked products")
file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/seconds.txt" "${NEBULA_MAKE_SECONDS}")
target_include_directories(view PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/include")
file(GENERATE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/executable-$<CONFIG>.txt" CONTENT "$<TARGET_FILE:view>")
""",
            encoding="utf-8",
        )
        subprocess.run(
            ["cmake", "-S", self.root, "-B", build],
            check=True,
            timeout=60,
        )

        def run(expected: int) -> Path:
            subprocess.run(
                ["cmake", "--build", build, "--target", "view", "--config", "Release"],
                check=True,
                timeout=60,
            )
            executable = (build / "executable-Release.txt").read_text(encoding="utf-8")
            result = subprocess.run(
                [executable], check=True, capture_output=True, text=True, timeout=10
            )
            self.assertEqual(staged.read_bytes(), header.read_bytes())
            self.assertEqual(
                (build / "include/cli/log_value.hpp").read_bytes(), log_header.read_bytes()
            )
            self.assertEqual(result.stdout.strip(), f"answer={expected} log={expected}")
            return Path(executable)

        product = run(1)
        seconds = (build / "seconds.txt").read_text(encoding="utf-8") == "ON"
        for value in (2, 3, 4):
            # Leave the original object timestamps intact for the first edit.
            # Then reproduce a link finishing one or more ticks later on Make.
            if seconds and value > 2:
                objects = list((build / "CMakeFiles/view.dir").rglob("*.o"))
                self.assertTrue(objects)
                for obj in objects:
                    stamp = obj.stat()
                    os.utime(
                        obj, ns=(stamp.st_atime_ns, stamp.st_mtime_ns - 2_000_000_000)
                    )
                os.utime(product, None)
            linked_at = product.stat().st_mtime_ns
            write_headers(value)
            for path, before in timestamps.items():
                os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
                self.assertEqual(before.st_mtime_ns, path.stat().st_mtime_ns)
                self.assertEqual(before.st_size, path.stat().st_size)
            run(value)
            if seconds:
                self.assertGreater(
                    staged.stat().st_mtime_ns // 1_000_000_000,
                    linked_at // 1_000_000_000,
                )
        staged.write_bytes(b"#define ANSWER 8\n")
        run(4)
        staged.unlink()
        run(4)
        unchanged = staged.stat()
        run(4)
        self.assertEqual(unchanged.st_ino, staged.stat().st_ino)
        self.assertEqual(unchanged.st_mtime_ns, staged.stat().st_mtime_ns)
        self.assertEqual(unchanged.st_ctime_ns, staged.stat().st_ctime_ns)
