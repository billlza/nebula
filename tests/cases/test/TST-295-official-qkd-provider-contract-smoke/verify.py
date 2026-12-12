import http.server
import json
import os
import sys
import threading
from pathlib import Path

repo_root = Path(os.environ["NEBULA_REPO_ROOT"])
sys.path.insert(0, str(repo_root / "tests" / "lib"))
from workspace_command import nebula, print_completed, require_success

binary = os.environ["NEBULA_BINARY"]
root = Path("work/official-qkd-provider")
app = root / "app"
(app / "src").mkdir(parents=True, exist_ok=True)

(app / "nebula.toml").write_text(
    f'''schema_version = 1

[package]
name = "official-qkd-provider-app"
version = "0.1.0"
entry = "src/main.nb"
src_dir = "src"

[dependencies]
qkd = {{ path = "{repo_root / "official" / "nebula-qkd"}" }}
''',
    encoding="utf-8",
)


class KmeHandler(http.server.BaseHTTPRequestHandler):
    def _send_json(self, status, payload):
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/qkd/api/v1/keys/sae-bob/status":
            self._send_json(
                200,
                {
                    "source_KME_ID": "lab-source-kme",
                    "target_KME_ID": "lab-target-kme",
                    "master_SAE_ID": "sae-alice",
                    "slave_SAE_ID": "sae-bob",
                    "key_size": 256,
                    "stored_key_count": 4,
                    "max_key_count": 16,
                    "max_key_per_request": 4,
                    "max_key_size": 512,
                },
            )
            return
        self._send_json(404, {"error": "unknown path"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8")
        if self.path == "/qkd/api/v1/keys/sae-bob/enc_keys":
            parsed = json.loads(body)
            if parsed.get("number") != 1 or parsed.get("size") != 256:
                self._send_json(400, {"error": "bad enc request"})
                return
            self._send_json(
                200, {"keys": [{"key_ID": "live-1", "key": "bGl2ZS1rZXk="}]}
            )
            return
        if self.path == "/qkd/api/v1/keys/sae-bob/dec_keys":
            parsed = json.loads(body)
            ids = parsed.get("key_IDs", [])
            if not ids or ids[0].get("key_ID") != "live-1":
                self._send_json(400, {"error": "bad dec request"})
                return
            self._send_json(
                200, {"keys": [{"key_ID": "live-1", "key": "bGl2ZS1kZWM="}]}
            )
            return
        self._send_json(404, {"error": "unknown path"})

    def log_message(self, *args):
        return


def check_command(*args: str | Path) -> None:
    result = nebula(binary, *args)
    require_success(result, f"provider {args[0]}")
    print_completed(result)


with http.server.ThreadingHTTPServer(("127.0.0.1", 0), KmeHandler) as server:
    template = Path(__file__).with_name("client.nb").read_text(encoding="utf-8")
    (app / "src/main.nb").write_text(
        template.replace("__PORT__", str(server.server_address[1])), encoding="utf-8"
    )
    executable = Path("artifacts/provider-client")
    check_command("update", app)
    check_command("check", app, "--warnings-as-errors")
    check_command("build", app, "--out", executable)
    thread = threading.Thread(target=server.serve_forever, name="provider-fixture")
    thread.start()
    try:
        check_command(
            "run", app, "--run-gate", "none", "--no-build", "--out", executable
        )
    finally:
        server.shutdown()
        thread.join(timeout=5)
        if thread.is_alive():
            raise RuntimeError("provider fixture did not stop")
