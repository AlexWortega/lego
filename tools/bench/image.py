"""Build a minimal offline solver image from explicitly allowed files."""

import argparse
import shutil
import subprocess
import sys
import urllib.request
import json
import tarfile
import hashlib
import base64
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
from brickwork.bench.docker_config import docker_env, project_settings  # noqa: E402

settings = project_settings()
ctx = root / "builds/solver-image"
p = argparse.ArgumentParser()
p.add_argument("--stage-only", action="store_true")
p.add_argument(
    "--arch", choices=["arm64", "amd64"], default=settings.get("arch", "arm64")
)
p.add_argument(
    "--network", default=settings.get("build_network"), help="Build-time Docker network"
)
args = p.parse_args()
ctx = ctx / args.arch
ctx.mkdir(parents=True, exist_ok=True)
arch = "aarch64" if args.arch == "arm64" else "x86_64"
vendor = "linux-" + ("arm64" if args.arch == "arm64" else "x64")
if not (ctx / "codex").exists():
    meta = json.load(
        urllib.request.urlopen(
            "https://registry.npmjs.org/@openai/codex/0.167.0-" + vendor
        )
    )["dist"]
    archive = ctx / "codex.tgz"
    if not archive.exists():
        urllib.request.urlretrieve(meta["tarball"], archive)
    assert (
        "sha512-"
        + base64.b64encode(hashlib.sha512(archive.read_bytes()).digest()).decode()
        == meta["integrity"]
    )
    with tarfile.open(archive) as t:
        for m in t:
            if m.isfile() and m.name.endswith(
                ("/bin/codex", "/bin/codex-code-mode-host", "/codex-path/rg")
            ):
                with (ctx / Path(m.name).name).open("wb") as f:
                    shutil.copyfileobj(t.extractfile(m), f)
    archive.unlink()
w = ctx / "wheels"
w.mkdir(exist_ok=True)
if not (w / "ready").exists():
    cmd = [
        sys.executable,
        "-m",
        "pip",
        "download",
        "--disable-pip-version-check",
        "--only-binary=:all:",
        "--python-version",
        "3.11",
        "--implementation",
        "cp",
        "--abi",
        "cp311",
        "--dest",
        str(w),
    ]
    for plat in (
        "manylinux_2_28_",
        "manylinux_2_27_",
        "manylinux_2_24_",
        "manylinux2014_",
        "manylinux_2_17_",
    ):
        cmd += ["--platform", plat + arch]
    subprocess.run(cmd + ["-r", str(root / "tools/bench/solver-linux.txt")], check=True)
    (w / "ready").touch()
for f in (
    "lego",
    "lego.py",
    "data/catalog.sqlite",
    "tools/bench/Dockerfile",
    "tools/bench/guest.py",
    "tools/bench/solver-guide.md",
):
    shutil.copy2(root / f, ctx / Path(f).name)
(ctx / "brickwork").mkdir(exist_ok=True)
for f in (
    "__init__",
    "catalog",
    "build",
    "layers",
    "inspection",
    "draft",
    "preview",
    "relay",
    "mechanism",
    "connections",
):
    shutil.copy2(root / "brickwork" / f"{f}.py", ctx / "brickwork")
shutil.copy2(root / "brickwork/preview_raster.c", ctx / "brickwork")
if not args.stage_only:
    network = ["--network", args.network] if args.network else []
    subprocess.run(
        ["docker", "build", *network, "-t", "brickwork-sol:2", str(ctx)],
        env=docker_env(),
        check=True,
    )
