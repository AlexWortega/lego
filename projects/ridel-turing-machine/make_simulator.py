"""Embed the board programs and transition engine in the standalone offline simulator."""

import json
from pathlib import Path

PROJECT = Path(__file__).resolve().parent


def build_page():
    template = (PROJECT / "machine.template.html").read_text()
    programs = json.loads((PROJECT / "programs.json").read_text())
    engine = (PROJECT / "engine.js").read_text()
    if template.count("/*__RIDEL_ENGINE__*/") != 1 or template.count("__RIDEL_PRESETS__") != 1:
        raise ValueError("Missing simulator template anchors")
    return template.replace("/*__RIDEL_ENGINE__*/", engine).replace(
        "__RIDEL_PRESETS__", json.dumps(programs, separators=(",", ":"))
    )


if __name__ == "__main__":
    (PROJECT / "machine.html").write_text(build_page())
