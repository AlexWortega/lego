"""One networkless Docker container per Codex session, with a host-side Responses relay."""

import asyncio
import hashlib
import json
import time
import uuid
import tarfile
import io
import re
import tempfile
import shutil
from pathlib import Path
from ..relay import Decoder
from .azure import api, credentials
from .docker_config import docker_env
from .corpus import OUT, load, save, select

IMAGE = "brickwork-sol:2"
SOLVER = "gpt-6.2-sol"


async def docker(*args):
    p = await asyncio.create_subprocess_exec(
        "docker", *args, stdout=-1, stderr=-1, env=docker_env()
    )
    data, err = await p.communicate()
    if p.returncode:
        raise RuntimeError(err.decode(errors="replace")[-900:])
    return data


def restrictions():
    return [
        "--network",
        "none",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        "128",
        "--memory",
        "3g",
        "--cpus",
        "2",
    ]


async def preflight(image=IMAGE):
    raw = await docker(
        "run",
        "--rm",
        *restrictions(),
        "--entrypoint",
        "python",
        image,
        "-c",
        """import os, socket, subprocess
from pathlib import Path
assert not any(k.startswith(('AZURE','HF_TOKEN','OPENAI_API_KEY')) or k.endswith('_API_KEY') for k in os.environ)
assert not any(Path(p).exists() for p in ['/opt/lego/data/references.sqlite','/opt/lego/projects','/opt/lego/brickwork/references.py','/var/run/docker.sock'])
assert not list(Path('/home').rglob('*.parquet'))
assert subprocess.run(['./lego','reference','x','--out','/tmp/ref'],capture_output=True).returncode!=0
assert subprocess.run(['./lego','parts','brick','--limit','1'],capture_output=True).returncode==0
assert subprocess.run(['apply_patch','*** Begin Patch\\n*** Add File: sample\\n+ok\\n*** End Patch'.replace('\\\\n','\\n')],capture_output=True).returncode==0
assert {name for _, name in socket.if_nameindex()}=={'lo'}
print(subprocess.check_output(['codex','--version'],text=True).strip())""",
    )
    return raw.decode().strip()


def delivered_calls(directory, max_calls=40):
    meter = directory / "meter.jsonl"
    if not meter.exists():
        return 0
    counts = [
        json.loads(line)["cumulative_calls"] for line in meter.read_text().splitlines()
    ]
    return max((n for n in counts if n <= max_calls), default=0)


def input_images(data):
    if isinstance(data, list):
        for item in data:
            yield from input_images(item)
    elif isinstance(data, dict):
        if data.get("type") == "input_image" and isinstance(data.get("image_url"), str):
            yield hashlib.sha256(data["image_url"].encode()).hexdigest()
        else:
            for value in data.values():
                if isinstance(value, (dict, list)):
                    yield from input_images(value)


async def copy_artifact(name, source, target):
    raw = await docker("cp", f"{name}:/work/{source}", "-")
    with tarfile.open(fileobj=io.BytesIO(raw)) as ar:
        member = ar.next()
        if not member or not member.isfile() or member.size > 8 << 20:
            raise ValueError("Invalid model artifact")
        target.write_bytes(ar.extractfile(member).read())


async def collect_edits(name, dest):
    """Keep editable generators and bounded named revisions from a trial."""
    listing = (await docker("diff", name)).decode(errors="replace")
    paths = []
    for line in listing.splitlines():
        match = re.fullmatch(
            r"[AC] /work/(candidate\.ldr|revisions/[A-Za-z0-9_-]+\.(?:ldr|png)|[A-Za-z0-9_-]+\.py)",
            line,
        )
        if match:
            paths.append(match[1])
    saved = []
    size = 0
    for source in sorted(paths)[:60]:
        target = dest / "workspace" / source
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            await copy_artifact(name, source, target)
        except (RuntimeError, ValueError):
            continue
        saved.append(source)
        size += target.stat().st_size
        if size >= 48 << 20:
            break
    return saved


async def run_one(
    key,
    sem,
    directory="runs",
    *,
    image=IMAGE,
    max_calls=40,
    minutes=30,
    refine=False,
    draft_only=False,
    brief_text=None,
    seed_files=(),
    effort="high",
):
    async with sem:
        dest = OUT / directory / key
        if (dest / "result.json").exists():
            return
        if dest.is_dir() and any(dest.iterdir()):
            interrupted = (
                dest.parent / ".interrupted" / f"{key}-{uuid.uuid4().hex[:10]}"
            )
            interrupted.parent.mkdir(exist_ok=True)
            dest.rename(interrupted)
        dest.mkdir(parents=True, exist_ok=True)
        brief = brief_text if brief_text is not None else load(OUT / "private" / key / "brief.json")["brief"]
        name = "lego-sol-" + uuid.uuid4().hex[:16]
        await docker("create", "--name", name, "-i", *restrictions(), image)
        started = time.monotonic()
        calls = 0
        invocations = 0
        usages = []
        reason = "completed"
        errors = []
        artifact = None
        editable_files = []
        images = set()
        first_image = None
        (dest / "meter.jsonl").write_text("")
        try:
            if seed_files:
                with tempfile.TemporaryDirectory() as tmp:
                    seed = Path(tmp) / "seed"
                    seed.mkdir(mode=0o755)
                    for source in seed_files:
                        shutil.copyfile(source, seed / source.name)
                    await docker("cp", str(seed), f"{name}:/work/seed")
            p = await asyncio.create_subprocess_exec(
                "docker",
                "start",
                "-ia",
                name,
                stdin=-1,
                stdout=-1,
                stderr=asyncio.subprocess.STDOUT,
                limit=64 << 20,
                env=docker_env(),
            )

            def reply(obj):
                p.stdin.write((json.dumps(obj) + "\n").encode())

            reply(
                {
                    "brief": brief,
                    "max_calls": max_calls,
                    "minutes": minutes,
                    "effort": effort,
                }
            )

            async def loop():
                nonlocal calls, invocations, reason, first_image
                with (dest / "trace.jsonl").open("w") as log:
                    decoder = Decoder()
                    while line := await p.stdout.readline():
                        msg = decoder.accept(line)
                        if msg is None:
                            continue
                        if "request" not in msg:
                            log.write(json.dumps(msg) + "\n")
                            log.flush()
                            if "diagnostic" in msg:
                                errors.append(msg["diagnostic"][:500])
                            continue
                        if draft_only and invocations:
                            try:
                                await docker(
                                    "exec",
                                    name,
                                    "test",
                                    "-s",
                                    "/work/revisions/draft.ldr",
                                )
                            except RuntimeError:
                                pass
                            else:
                                reason = "draft_ready"
                                return
                        req = msg["request"]
                        invocations += 1
                        if (
                            req.get("model") != SOLVER
                            or req.get("previous_response_id")
                            or invocations > max_calls + 15
                        ):
                            raise ValueError(
                                "Unexpected provider request or excessive turns"
                            )
                        req["store"] = False
                        req.setdefault("reasoning", {})["effort"] = effort
                        for k in ("prompt_cache_retention", "safety_identifier"):
                            req.pop(k, None)
                        if any(
                            t.get("type") not in ("function", "custom", "namespace")
                            for t in req.get("tools", [])
                        ):
                            raise ValueError("Only local client tools permitted")
                        if refine:
                            images.update(input_images(req.get("input", [])))
                            if images and first_image is None:
                                first_image = round(time.monotonic() - started, 2)
                        raw, ct = await asyncio.to_thread(api, req, deadline=started + minutes * 60)
                        body = raw.decode()
                        events = []
                        for line in body.splitlines():
                            if line.startswith("data: {"):
                                e = json.loads(line[6:])
                                if e.get("type") == "response.completed":
                                    events.append(e["response"])
                        if not events and "application/json" in ct:
                            events = [json.loads(body)]
                        for event in events:
                            actual = str(event.get("model", ""))
                            if actual != SOLVER and not actual.startswith(SOLVER + "-"):
                                raise ValueError(f"Unexpected model returned: {actual}")
                            usages.append(event.get("usage", {}))
                            calls += sum(
                                o.get("type") in ("function_call", "custom_tool_call")
                                for o in event.get("output", [])
                            )
                        with (dest / "meter.jsonl").open("a") as meter:
                            meter.write(
                                json.dumps(
                                    {
                                        "turn": invocations,
                                        "elapsed_seconds": round(
                                            time.monotonic() - started, 2
                                        ),
                                        "usage": [e.get("usage") for e in events],
                                        "cumulative_calls": calls,
                                    }
                                )
                                + "\n"
                            )
                        if calls > max_calls:
                            reason = "tool_limit"
                            return
                        reply({"body": body, "type": ct, "status": 200})
                        await p.stdin.drain()
                    decoder.finish()
                await p.wait()
                if p.returncode:
                    reason = "agent_error"

            try:
                await asyncio.wait_for(loop(), minutes * 60)
            except asyncio.TimeoutError:
                reason = "timeout"
            except Exception as e:
                reason = "provider_error"
                errors.append(str(e)[:1100])
            await docker("stop", "-t", "1", name)
            try:
                source = (
                    "revisions/draft.ldr" if reason == "draft_ready" else "model.ldr"
                )
                await copy_artifact(name, source, dest / "model.ldr")
                artifact = "model.ldr"
            except (RuntimeError, ValueError) as e:
                errors.append(str(e)[:200])
            if refine:
                editable_files = await collect_edits(name, dest)
                try:
                    await copy_artifact(name, "revisions/draft.ldr", dest / "draft.ldr")
                except (RuntimeError, ValueError):
                    pass
        finally:
            await docker("rm", "-f", name)
        save(
            dest / "result.json",
            dict(
                task=key,
                solver=SOLVER,
                reason=reason,
                artifact=artifact,
                editable_files=editable_files,
                wall_seconds=round(time.monotonic() - started, 2),
                tool_calls=delivered_calls(dest, max_calls),
                max_calls=max_calls,
                minutes=minutes,
                effort=effort,
                distinct_images_sent=len(images) if refine else None,
                first_image_seconds=first_image,
                requested_tool_calls=calls,
                requests=invocations,
                usage=usages,
                errors=errors[-5:],
            ),
        )


async def run(split, jobs, retry_infra=False):
    manifest = select()
    credentials()
    # Continue frozen cohorts with the image originally used for them.
    isolation = OUT / "isolation.json"
    image = load(isolation)["image"] if isolation.exists() else IMAGE
    version = await preflight(image)
    save(
        OUT / "isolation.json",
        dict(
            network="loopback only",
            codex=version,
            image=(await docker("image", "inspect", "--format", "{{.Id}}", image))
            .decode()
            .strip(),
        ),
    )
    keys = (
        manifest["pilot"]
        if split == "pilot"
        else [
            r["task"] for r in manifest["tasks"] if r["task"] not in manifest["pilot"]
        ]
    )
    sem = asyncio.Semaphore(jobs)
    if retry_infra:
        keys = [
            k
            for k in keys
            if (OUT / "runs" / k / "result.json").exists()
            and load(OUT / "runs" / k / "result.json")["reason"] == "provider_error"
        ]
    await asyncio.gather(
        *(
            run_one(k, sem, "infra-retry" if retry_infra else "runs", image=image)
            for k in keys
        )
    )
