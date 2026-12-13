"""Create a real host executable for exit propagation and option rejection tests."""

import os
import subprocess
import sys
from pathlib import Path


def create_exit_fixture(output: Path, code: int) -> None:
    if not 0 <= code <= 255:
        raise ValueError("expected a portable process exit code")
    marker = f"exit-fixture-ran-{code}"
    if os.name == "nt":
        # CreateProcessW cannot directly execute a POSIX shell script.
        source = f'#include <cstdio>\nint main() {{ std::puts("{marker}"); return {code}; }}\n'
        subprocess.run(
            [os.getenv("CXX") or "clang++", "-x", "c++", "-", "-o", str(output)],
            input=source,
            text=True,
            check=True,
        )
    else:
        output.write_text(f"#!/bin/sh\necho {marker}\nexit {code}\n", encoding="ascii")
        output.chmod(0o700)


if __name__ == "__main__":
    create_exit_fixture(Path(sys.argv[1]), int(sys.argv[2]))
