"""Pinned, evaluator-only reference selection."""

from collections import Counter, defaultdict
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
import re
import numpy as np
import pyarrow.parquet as pq
from PIL import Image
from huggingface_hub import snapshot_download
from brickwork.references import REV, REPO, values

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "builds" / "sol-benchmark"


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2))
    tmp.replace(path)


def load(path):
    return json.loads(path.read_text())


def visible_parts(data):
    objects = data["file"]["objects"]
    keys = objects["keys"]
    listing = objects["list"]
    nodes = {}
    for i, obj in listing.items() if isinstance(listing, dict) else enumerate(listing):
        if isinstance(obj, (dict, list)):
            nodes[str(i)] = {
                keys[int(k)]: v
                for k, v in (obj.items() if isinstance(obj, dict) else enumerate(obj))
            }
    library = {
        (scope, str(v["id"])): str(
            v.get("extra", {}).get("reference") or (scope + ":" + str(v["id"]))
        )
        for scope, items in data["library"].items()
        for v in values(items)
        if isinstance(v, dict) and "id" in v
    }
    visibility = {}

    def shown(i, seen):
        if i in visibility:
            return visibility[i]
        if i in seen or i not in nodes:
            return False
        n = nodes[i]
        result = n.get("visible", True) and (
            "parent" not in n or shown(str(n["parent"]), seen | {i})
        )
        visibility[i] = result
        return result

    return [
        (
            library.get((v.get("scope", "official"), str(v.get("id")))),
            v.get("color"),
            v.get("matrix"),
        )
        for i, v in nodes.items()
        if v.get("type") == "part" and shown(i, set())
    ]


def category(title):
    for name, pat in [
        (
            "vehicles",
            "car|truck|porsche|ferrari|train|racer|ford|engine|vehicle|bus|motor|tank|locomotive",
        ),
        ("craft", "ship|plane|fighter|wing|shuttle|cruiser|jet|falcon|aircraft"),
        (
            "structures",
            "house|building|tower|castle|church|station|office|temple|bridge|shop|hotel",
        ),
        (
            "characters",
            "gundam|mech|robot|character|spider.man|dragon|warrior|figure|droid",
        ),
        ("scenes", "scene|diorama|battle|street|forest|village|landscape"),
    ]:
        if re.search(pat, title, re.I):
            return name
    return "other"


def select():
    manifest = OUT / "manifest.json"
    if manifest.exists():
        cached = load(manifest)
        if cached["revision"] != REV:
            raise ValueError("Benchmark manifest is from a different dataset revision")
        return cached
    try:
        snap = snapshot_download(
            REPO, repo_type="dataset", revision=REV, local_files_only=True
        )
    except FileNotFoundError:
        snap = snapshot_download(
            REPO, repo_type="dataset", revision=REV, allow_patterns=["data/*.parquet"]
        )
    shards = sorted((Path(snap) / "data").glob("*.parquet"))
    if len(shards) != 44:
        snap = snapshot_download(
            REPO, repo_type="dataset", revision=REV, allow_patterns=["data/*.parquet"]
        )
        shards = sorted((Path(snap) / "data").glob("*.parquet"))
    if len(shards) != 44:
        raise ValueError("Incomplete pinned snapshot (expected 44 shards)")
    stats = Counter()
    candidates = []
    for shard in shards:
        pf = pq.ParquetFile(shard)
        for group in range(pf.num_row_groups):
            meta = pf.read_row_group(
                group,
                columns=[
                    "model_id",
                    "likes",
                    "title",
                    "author",
                    "description",
                    "model_json_sha256",
                ],
            ).to_pylist()
            stats["rows"] += len(meta)
            ids = [i for i, r in enumerate(meta) if (r["likes"] or 0) >= 5]
            if not ids:
                continue
            rows = pf.read_row_group(group, columns=["model_json", "render"])
            for i in ids:
                r = meta[i]
                stats["liked"] += 1
                raw = rows["model_json"][i].as_py()
                if sha256(raw.encode()).hexdigest() != r["model_json_sha256"]:
                    raise ValueError("Checksum mismatch")
                parts = visible_parts(json.loads(raw)["data"])
                refs = Counter(ref for ref, c, m in parts if ref)
                if len(parts) < 300 or len(refs) < 40:
                    continue
                img = rows["render"][i].as_py()["bytes"]
                im = Image.open(BytesIO(img)).convert("L").resize((9, 8))
                pixels = np.asarray(im)
                bits = np.packbits(pixels[:, 1:] > pixels[:, :-1]).tobytes()
                geometry = sha256(
                    json.dumps(
                        sorted(json.dumps(x, sort_keys=True) for x in parts)
                    ).encode()
                ).hexdigest()
                key = sha256((REV + r["model_id"]).encode()).hexdigest()[:14]
                loc = OUT / "private" / key
                loc.mkdir(parents=True, exist_ok=True)
                (loc / "reference.png").write_bytes(img)
                r.update(
                    task=key,
                    parts=len(parts),
                    unique=len(refs),
                    theme=category(r["title"] or ""),
                    geometry=geometry,
                    dh=int.from_bytes(bits, "big"),
                    refs=refs,
                    shard=shard.name,
                    group=group,
                    row=i,
                )
                candidates.append(r)
    kept = []
    seen = set()
    Counter()
    for r in sorted(candidates, key=lambda m: (-m["likes"], m["task"])):
        if r["geometry"] in seen or any(
            (q["dh"] ^ r["dh"]).bit_count() <= 7
            and sum((q["refs"] & r["refs"]).values()) / max(q["parts"], r["parts"])
            >= 0.86
            for q in kept
        ):
            stats["duplicates"] += 1
            continue
        seen.add(r["geometry"])
        kept.append(r)
    buckets = defaultdict(list)
    for r in kept:
        buckets[r["likes"] >= 10, r["theme"]].append(r)
    chosen = []
    for tier in (True, False):
        groups = [buckets[k] for k in sorted(buckets) if k[0] == tier]
        while len(chosen) < 1000 and any(groups):
            for g in groups:
                if g and len(chosen) < 1000:
                    chosen.append(g.pop(0))
    for r in chosen:
        r.pop("refs")
    # Deterministic theme round-robin across different complexity bands.
    pool = defaultdict(list)
    for r in sorted(chosen, key=lambda r: r["parts"]):
        pool[r["theme"]].append(r)
    pilot = []
    for j in range(10):
        k = sorted(pool)[j % len(pool)]
        g = pool[k]
        pilot.append(g.pop(int((0.15 if j % 2 == 0 else 0.8) * (len(g) - 1)))["task"])
    stats.update(complex_before_dedup=len(candidates), selected=len(chosen))
    out = dict(
        revision=REV,
        counts=stats,
        themes=Counter(r["theme"] for r in chosen),
        authors=Counter(r["author"] for r in chosen),
        pilot=pilot,
        tasks=chosen,
    )
    save(manifest, out)
    return out
