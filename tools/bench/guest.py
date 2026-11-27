"""Container PID 1. Only the Responses endpoint is relayed over standard IO."""

import http.server
import json
import os
import subprocess
import sys
import threading
import zstandard
from pathlib import Path
from brickwork.relay import frames


output_lock = threading.Lock()


def emit(obj):
    # A Codex trace event and a large relay request may arrive from different threads.
    with output_lock:
        sys.stdout.writelines(frames(obj))
        sys.stdout.flush()


class Bridge(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.path != "/v1/responses":
            return self.send_error(404)
        buf = self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers.get("Content-Encoding") == "zstd":
            buf = zstandard.ZstdDecompressor().decompress(buf, max_output_size=32 << 20)
        emit({"request": json.loads(buf)})
        answer = json.loads(sys.stdin.readline())
        raw = answer["body"].encode()
        self.send_response(answer["status"])
        self.send_header("Content-Type", answer["type"])
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def main():
    Path(os.environ["CODEX_HOME"]).mkdir(exist_ok=True)
    config = json.loads(sys.stdin.readline())
    brief = config["brief"]
    srv = http.server.HTTPServer(("127.0.0.1", 0), Bridge)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cmd = [
        "codex",
        "exec",
        "--json",
        "--skip-git-repo-check",
        "--ephemeral",
        "-s",
        "danger-full-access",
        "-m",
        "gpt-6.2-sol",
        "-c",
        'web_search="disabled"',
        "-c",
        'model_provider="relay"',
        "-c",
        f'model_reasoning_effort="{config.get("effort", "high")}"',
        "-c",
        'model_providers.relay.name="Benchmark relay"',
        "-c",
        'model_providers.relay.wire_api="responses"',
        "-c",
        f'model_providers.relay.base_url="http://127.0.0.1:{srv.server_port}/v1"',
    ]
    prompt = (
        "Build a LEGO model from the brief below. Follow the /work/AGENTS.md build and visual refinement workflow. "
        f"Budget: {config['max_calls']} tool calls, {config['minutes']} minutes. Use ./lego, "
        "open your own renders, compare versions, and leave the strongest model in /work/model.ldr.\n\n"
        + brief
    )
    Path("brief.txt").write_text(brief)
    proc = subprocess.Popen(
        cmd + [prompt],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    for line in proc.stdout:
        try:
            emit({"event": json.loads(line)})
        except ValueError:
            emit({"diagnostic": line[:2000]})
    sys.exit(proc.wait())


if __name__ == "__main__":
    main()
