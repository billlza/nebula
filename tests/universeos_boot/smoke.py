"""Opt-in UniverseOS smoke. One digest-bound bundle per stage, no implicit download."""

from __future__ import annotations

import argparse
import os
import sys
import tarfile
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.process_containment import InvocationError

from universeos_boot.link import build
from universeos_boot.media import assemble, run_guest
from universeos_boot.verified import MIB, publish, snapshot


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("stage", choices=["link", "image", "run"])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--input",
        type=Path,
        required=True,
        help="Nebula compiler for link, previous bundle otherwise",
    )
    parser.add_argument("--sha256", required=True, help="trusted digest of --input")
    parser.add_argument("--clang", type=Path)
    parser.add_argument("--lld", type=Path)
    parser.add_argument("--tools", type=Path, help="private extracted usr directory")
    parser.add_argument("--limine", type=Path, help="pinned limine-binary.tar.gz")
    args = parser.parse_args()
    present = {
        name
        for name in ("clang", "lld", "tools", "limine")
        if getattr(args, name) is not None
    }
    required = {
        "link": {"clang", "lld"},
        "image": {"tools", "limine"},
        "run": {"tools"},
    }[args.stage]
    if present != required:
        parser.error(
            f"{args.stage} requires exactly {', '.join('--' + k for k in sorted(required))} in addition to the input and output"
        )
    if os.name != "posix" or os.geteuid() == 0:
        parser.error("run on a supported host as a non-root user")
    if args.out.is_symlink() or args.out.exists():
        parser.error("output already exists")
    with open(os.devnull, "rb") as devnull:
        os.dup2(devnull.fileno(), 0)
    with tempfile.TemporaryDirectory(
        dir=args.out.absolute().parent, prefix=".uos-"
    ) as stage:
        work = Path(stage)
        if args.stage == "link":
            data = build(work, args.input, args.sha256, args.clang, args.lld)
        else:
            previous = snapshot(args.input, 16 * MIB, args.sha256)
            if args.stage == "image":
                data = assemble(work, args.tools, previous, args.limine)
            else:
                data = run_guest(work, args.tools, previous)
        digest = publish(work, args.out, data)
    print(f"{args.stage} {digest} {args.out}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, tarfile.TarError, InvocationError) as exc:
        sys.exit(f"boot smoke failed: {exc}")
