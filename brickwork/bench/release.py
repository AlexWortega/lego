"""Export public prompts independently of private evaluation inputs."""

from hashlib import sha256
from statistics import median
import json
from .corpus import OUT, select, save, load


def export():
    m = select()
    tasks = m["tasks"]
    rows = []
    private = []
    cases = set(m["pilot"])
    for r in tasks:
        folder = OUT / "private" / r["task"]
        b = load(folder / "brief.json")
        if b["key"] != r["task"] or not 5 <= len(b["checks"]) <= 8:
            raise ValueError(r["task"])
        rows.append(
            dict(
                task=r["task"],
                split="pilot" if r["task"] in cases else "holdout",
                brief=b["brief"],
            )
        )
        private.append(
            dict(
                task=r["task"],
                reference_hash=sha256(
                    (folder / "reference.png").read_bytes()
                ).hexdigest(),
                brief_hash=sha256((folder / "brief.json").read_bytes()).hexdigest(),
            )
        )
    if len({r["task"] for r in rows}) != len(rows) or len(
        {v["reference_hash"] for v in private}
    ) != len(rows):
        raise ValueError("Duplicate selected task or reference image")
    stream = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    temp = OUT / "tasks.tmp"
    temp.write_text(stream)
    temp.replace(OUT / "tasks.jsonl")

    def spread(field):
        v = [r[field] for r in tasks]
        return dict(min=min(v), median=median(v), max=max(v))

    save(
        OUT / "dataset.json",
        dict(
            revision=m["revision"],
            counts=m["counts"],
            author_count=len(m["authors"]),
            likes=spread("likes"),
            visible_parts=spread("parts"),
            used_part_types=spread("unique"),
            pilot=len(cases),
            holdout=len(tasks) - len(cases),
            prompts_sha256=sha256(stream.encode()).hexdigest(),
            source_title_buckets=m["themes"],
            items=private,
        ),
    )
