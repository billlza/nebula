#!/usr/bin/env python3
"""Exercise the generated HTTP template under owned service containment."""

from __future__ import annotations

import os
import socket
import sys
import time
from pathlib import Path

from service_probe import fail_with_output, start_process, terminate_process


MAX_RESPONSE_BYTES = 64 * 1024
START_TIMEOUT_SECONDS = 30.0


def write_server_source(server_path: Path, port_path: Path) -> None:
    server_path.write_text(
        f"""module server
import std::env
import std::fs
import std::http
import std::json
import std::net
import std::result

fn bind_port() -> Result<Int, String> {{
  return get_int_or("PORT", 40480)
}}

async fn handle_request(request: Request) -> Response {{
  return await dispatch2(
    request,
    Get,
    "/healthz",
    handle_health,
    Get,
    "/hello/:name",
    handle_hello,
    not_found_text("not found")
  )
}}

async fn handle_health(request: Request) -> Response {{
  return ok_text("ok")
}}

async fn handle_hello(request: Request) -> Response {{
  match route_param1("/hello/:name", request) {{
    Ok(name) => {{
      return ok_text(name)
    }}
    Err(msg) => {{
      return internal_error_text(msg)
    }}
  }}
}}

async fn run_service() -> Result<Void, String> {{
  match bind_port() {{
    Ok(port) => {{
      match ipv4("127.0.0.1", port) {{
        Ok(addr) => {{
          match await bind(addr) {{
            Ok(listener) => {{
              match listener.local_addr() {{
                Ok(bound_addr) => {{
                  match bound_addr.port() {{
                    Ok(actual_port) => {{
                      match write_string("{port_path}", stringify(int_value(actual_port))) {{
                        Ok(_) => {{
                          return await serve(listener, handle_request)
                        }}
                        Err(msg) => {{ return Err(msg) }}
                      }}
                    }}
                    Err(msg) => {{ return Err(msg) }}
                  }}
                }}
                Err(msg) => {{ return Err(msg) }}
              }}
            }}
            Err(msg) => {{ return Err(msg) }}
          }}
        }}
        Err(msg) => {{ return Err(msg) }}
      }}
    }}
    Err(msg) => {{ return Err(msg) }}
  }}
}}
""",
        encoding="utf-8",
    )


def round_trip(
    process,
    output,
    port: int,
    request_bytes: bytes,
    destination: Path,
    timeout_seconds: float,
) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3) as client:
                client.sendall(request_bytes)
                response = bytearray()
                while True:
                    chunk = client.recv(4096)
                    if not chunk:
                        break
                    if len(response) > MAX_RESPONSE_BYTES - len(chunk):
                        raise RuntimeError("HTTP template response exceeded its byte limit")
                    response.extend(chunk)
                destination.write_text(response.decode("utf-8"), encoding="utf-8")
                return
        except OSError:
            if process.poll() is not None:
                fail_with_output(
                    process,
                    output,
                    f"HTTP template service exited early: rc={process.returncode}",
                )
            time.sleep(0.05)
    fail_with_output(process, output, "HTTP template request timed out")


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        raise SystemExit(
            "usage: http_template_scenario.py NEBULA_BINARY PROJECT_ROOT PORT_FILE"
        )
    binary = Path(argv[1]).resolve()
    project_root = Path(argv[2]).resolve()
    port_path = Path(argv[3]).resolve()
    write_server_source(project_root / "src" / "server.nb", port_path)
    env = {**os.environ, "PORT": "0"}
    process, output = start_process(
        [str(binary), "run", str(project_root), "--run-gate", "none"],
        "http_template_unused_observe_event",
        env=env,
        thread_name_prefix="http-template-scenario",
    )
    try:
        deadline = time.monotonic() + START_TIMEOUT_SECONDS
        port = None
        while time.monotonic() < deadline:
            if process.poll() is not None:
                fail_with_output(
                    process,
                    output,
                    f"HTTP template service exited before ready: rc={process.returncode}",
                )
            try:
                candidate = int(port_path.read_text(encoding="utf-8").strip())
                if 0 < candidate <= 65535:
                    port = candidate
                    break
            except (FileNotFoundError, ValueError):
                time.sleep(0.05)
        if port is None:
            fail_with_output(process, output, "HTTP template did not publish a port")
        round_trip(
            process,
            output,
            port,
            b"GET /healthz HTTP/1.1\r\nHost: localhost\r\nContent-Length: 0\r\n\r\n",
            Path("work/new_http_health.txt"),
            8.0,
        )
        round_trip(
            process,
            output,
            port,
            b"GET /hello/nebula HTTP/1.1\r\nHost: localhost\r\nContent-Length: 0\r\n\r\n",
            Path("work/new_http_hello.txt"),
            3.0,
        )
    finally:
        terminate_process(process, output)
        stdout, stderr = output.snapshots()
        Path("work/new_http_stdout.txt").write_text(stdout, encoding="utf-8")
        Path("work/new_http_stderr.txt").write_text(stderr, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
