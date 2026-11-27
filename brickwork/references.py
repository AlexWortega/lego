"""Search the private paired corpus locally and retrieve the exact source pair."""

import csv
import hashlib
import json
import os
import sqlite3
import tempfile
from collections import Counter
from contextlib import closing
from pathlib import Path

import pyarrow.parquet as pq
from huggingface_hub import hf_hub_download, snapshot_download

from .catalog import DATA

REPO = "AlexWortega/mecabricks-json-render-pairs"
REV = "58b1ec78f3de9242f3d1629462c8d784cea12b84"
INDEX = DATA / "references.sqlite"


def values(collection):
    return collection.values() if isinstance(collection, dict) else collection


def part_entries(data):
    """Decode the scene's own key table; group/scene/camera nodes are excluded."""
    objects = data["file"]["objects"]
    keys = objects["keys"]
    for obj in values(objects["list"]):
        if not isinstance(obj, (dict, list)):
            continue
        fields = obj.items() if isinstance(obj, dict) else enumerate(obj)
        node = {keys[int(i)]: val for i, val in fields}
        if node.get("type") == "part":
            yield node


def official_parts(data):
    for item in values(data["library"]["official"]):
        if isinstance(item, dict) and item.get("type") == "part":
            ref = item["extra"].get("reference")
            if ref:
                yield (
                    str(ref),
                    str(item["id"]),
                    item.get("name"),
                    item["extra"].get("configuration"),
                )


def index(snapshot=None):
    if snapshot is None:
        snapshot = snapshot_download(
            REPO,
            repo_type="dataset",
            revision=REV,
            allow_patterns=["data/*.parquet"],
            max_workers=4,
        )
    files = sorted((Path(snapshot) / "data").glob("*.parquet"))
    if not files:
        raise ValueError("No train shards found")
    DATA.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DATA) as tmp:
        path = Path(tmp) / INDEX.name
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE models(model_id TEXT PRIMARY KEY,title TEXT,author TEXT,likes INTEGER,
                    shard TEXT,row_group INTEGER,row_index INTEGER);
                CREATE TABLE library(reference TEXT,model_id TEXT,PRIMARY KEY(reference,model_id)) WITHOUT ROWID;
            """)
            parts = {}
            for file in files:
                parquet = pq.ParquetFile(file)
                for group in range(parquet.num_row_groups):
                    offset = 0
                    for batch in parquet.iter_batches(
                        batch_size=12,
                        row_groups=[group],
                        columns=["model_id", "title", "author", "likes", "model_json"],
                    ):
                        for r in batch.to_pylist():
                            model_id = r["model_id"]
                            db.execute(
                                "INSERT INTO models VALUES (?,?,?,?,?,?,?)",
                                (
                                    model_id,
                                    r["title"],
                                    r["author"],
                                    r["likes"],
                                    file.name,
                                    group,
                                    offset,
                                ),
                            )
                            data = json.loads(r["model_json"])["data"]
                            refs = set()
                            for ref, internal_id, name, config in official_parts(data):
                                parts.setdefault((ref, internal_id), (name, config))
                                refs.add(ref)
                            db.executemany(
                                "INSERT INTO library VALUES (?,?)",
                                ((ref, model_id) for ref in refs),
                            )
                            offset += 1
            frequencies = dict(
                db.execute("SELECT reference,count(*) FROM library GROUP BY reference")
            )
            with (Path(tmp) / "mecabricks-parts.csv").open(
                "w", newline="", encoding="utf-8"
            ) as dest:
                writer = csv.writer(dest)
                writer.writerow(
                    (
                        "reference",
                        "mecabricks_id",
                        "name",
                        "configuration",
                        "models_listing_reference",
                    )
                )
                for (ref, internal_id), (name, config) in sorted(parts.items()):
                    writer.writerow((ref, internal_id, name, config, frequencies[ref]))
        os.replace(Path(tmp) / "mecabricks-parts.csv", DATA / "mecabricks-parts.csv")
        os.replace(path, INDEX)


def open_index():
    if not INDEX.is_file():
        raise ValueError(
            "Run ./lego refs-sync with access to the Hugging Face dataset first"
        )
    db = sqlite3.connect(INDEX.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def search(query, part, limit):
    with closing(open_index()) as db:
        return list(
            db.execute(
                """
            SELECT model_id,title,author,likes FROM models m
            WHERE (m.title LIKE ? OR m.model_id=?) AND (? IS NULL OR EXISTS
               (SELECT 1 FROM library WHERE reference=? AND model_id=m.model_id))
            ORDER BY likes DESC,model_id LIMIT ?
        """,
                ("%" + query + "%", query, part, part, limit),
            )
        )


def extract(model_id, folder):
    with closing(open_index()) as db:
        loc = db.execute(
            "SELECT * FROM models WHERE model_id=?", (model_id,)
        ).fetchone()
    if not loc:
        raise ValueError(f"Unknown Mecabricks model {model_id}")
    filename = "data/" + loc["shard"]
    try:
        path = hf_hub_download(
            REPO, filename, repo_type="dataset", revision=REV, local_files_only=True
        )
    except FileNotFoundError:
        path = hf_hub_download(REPO, filename, repo_type="dataset", revision=REV)
    table = pq.ParquetFile(path).read_row_group(loc["row_group"])
    r = table.slice(loc["row_index"], 1).to_pylist()[0]
    raw = r.pop("model_json").encode()
    if (
        r["model_id"] != model_id
        or hashlib.sha256(raw).hexdigest() != r["model_json_sha256"]
    ):
        raise ValueError("Model identity or JSON checksum mismatch")
    render = r.pop("render")["bytes"]
    if not render.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Unexpected thumbnail format")
    data = json.loads(raw)["data"]
    entries = {
        (scope, str(item["id"])): item
        for scope, collection in data["library"].items()
        for item in values(collection)
        if isinstance(item, dict) and "id" in item
    }
    counts = Counter()
    for n in part_entries(data):
        scope, part_id = n.get("scope", "official"), str(n.get("id"))
        entry = entries.get((scope, part_id), {})
        reference = entry.get("extra", {}).get("reference", "")
        color = json.dumps(n.get("color"), separators=(",", ":"))
        counts[scope, part_id, str(reference), color] += 1
    r.update(dataset=REPO, revision=REV, part_instances=sum(counts.values()))
    folder = Path(folder)
    folder.parent.mkdir(parents=True, exist_ok=True)
    if folder.exists():
        raise ValueError(
            f"Output already exists: {folder}. Choose a new --out directory"
        )
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        stage = Path(tmp) / "pair"
        stage.mkdir()
        (stage / "model.json").write_bytes(raw)
        (stage / "preview.png").write_bytes(render)
        (stage / "source.json").write_text(
            json.dumps(r, indent=2, ensure_ascii=False) + "\n"
        )
        with (stage / "parts.csv").open("w", newline="", encoding="utf-8") as dest:
            writer = csv.writer(dest)
            writer.writerow(
                ("scope", "mecabricks_id", "reference", "mecabricks_color", "instances")
            )
            writer.writerows((*key, q) for key, q in sorted(counts.items()))
        stage.rename(folder)
    return r
