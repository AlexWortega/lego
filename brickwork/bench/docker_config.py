"""Docker endpoint scoped to the LEGO workspace; shell overrides take precedence."""

import json
import os
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[2] / "data" / "bench-docker.json"


def project_settings():
    if (
        os.environ.get("DOCKER_CONTEXT")
        or os.environ.get("DOCKER_HOST")
        or not CONFIG.is_file()
    ):
        return {}
    return json.loads(CONFIG.read_text())


def docker_env():
    env = {key: value for key, value in os.environ.items() if not key.endswith("_API_KEY")}
    if not env.get("DOCKER_CONTEXT") and not env.get("DOCKER_HOST"):
        host = project_settings().get("host")
        socket = Path.home() / ".lima/lego-bench/sock/docker.sock"
        if host:
            env["DOCKER_HOST"] = host
        elif socket.is_socket():
            env["DOCKER_HOST"] = f"unix://{socket}"
    return env
