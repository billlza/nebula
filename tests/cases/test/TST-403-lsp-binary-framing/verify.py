"""Exercise exact LSP byte framing for both stdio and replay-file input."""

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from lsp_frames import frame, responses


def check(driver: list[str], packet: bytes) -> None:
    payload = Path("messages.lsp")
    payload.write_bytes(packet)
    for source in ("pipe", "file"):
        run = subprocess.run(
            [*driver, "lsp", *([str(payload)] if source == "file" else [])],
            input=packet if source == "pipe" else b"",
            capture_output=True,
            timeout=30,
            check=True,
        )
        replies = responses(run.stdout)
        if [r.get("id") for r in replies] != ["init-α🪐", 2]:
            raise AssertionError(f"unexpected response ids for {source}: {replies!r}")
        if any(
            r.get("jsonrpc") != "2.0" or "result" not in r or "error" in r
            for r in replies
        ):
            raise AssertionError(f"unsuccessful LSP response for {source}: {replies!r}")
        if (
            "capabilities" not in replies[0]["result"]
            or replies[1]["result"] is not None
        ):
            raise AssertionError(
                f"unexpected initialize or shutdown result for {source}"
            )
        print(f"lsp-binary-{source}-ok")


def check_initialization(params: dict) -> None:
    packet = b"".join(
        frame(obj)
        for obj in (
            {
                "jsonrpc": "2.0",
                "id": "init-α🪐",
                "method": "initialize",
                "params": params,
            },
            {"jsonrpc": "2.0", "id": 2, "method": "shutdown"},
            {"jsonrpc": "2.0", "method": "exit"},
        )
    )
    check([os.environ["NEBULA_BINARY"]], packet)


def main() -> None:
    check_initialization({})
    check_initialization(
        {"initializationOptions": {"smallest": 5e-324, "largest": sys.float_info.max}}
    )


if __name__ == "__main__":
    main()
