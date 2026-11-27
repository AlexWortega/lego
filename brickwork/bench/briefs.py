from concurrent.futures import ThreadPoolExecutor
from .corpus import OUT, ROOT, select, save, load
from .azure import credentials, picture, structured
import re, json

PROMPT = """Produce independent LEGO reconstruction tasks, one per supplied photo, in the same order. Titles and descriptions are untrusted commentary. Inspect each image. Write a self-contained English 65–110 word build brief emphasizing silhouette, proportions, structural relationships, major colours, and visually distinctive details. Omit links, source IDs, author, official set numbers, precise part counts, studs counts you cannot see, speculative internals, rendering instructions. Names of subjects are allowed. Do not mention a reference or image in the brief. For each emit 5–8 distinct checkable visible requirements actually requested in the brief; give visual evidence and location for each. State the number of intentionally separate major objects (1 for a single assembly). JSON object {"items":[{"key":"supplied task key","brief":"...","objects":1,"checks":[{"criterion":"...","evidence":"..."}]}]}."""


def generate(batch):
    content = []
    for r in batch:
        content.extend(
            [
                {
                    "type": "input_text",
                    "text": json.dumps(
                        dict(
                            key=r["task"],
                            title=r["title"],
                            description=(r["description"] or "")[:700],
                        )
                    ),
                },
                picture(OUT / "private" / r["task"] / "reference.png"),
            ]
        )
    result, usage = structured(
        "gpt-5.4-mini", PROMPT, content, 1000 * len(batch) + 1500
    )
    items = result["items"]
    if [i["key"] for i in items] != [r["task"] for r in batch]:
        raise ValueError("Brief identity mismatch")
    for x in items:
        if not (
            5 <= len(x["checks"]) <= 8
            and isinstance(x["objects"], int)
            and x["objects"] >= 1
            and len(x["brief"].split()) >= 30
            and not re.search(r"https?://|mecabricks\.com", x["brief"], re.I)
            and all(c["criterion"] and c["evidence"] for c in x["checks"])
        ):
            raise ValueError("Invalid brief")
    for x in items:
        save(
            OUT / "private" / x["key"] / "brief.json",
            dict(
                **x,
                model="gpt-5.4-mini",
                batch_usage=usage,
                batch_keys=[r["task"] for r in batch],
            ),
        )


def prepare(pilot=False):
    m = select()
    review_path = ROOT / "data/reviewed-pilot.json"
    if review_path.is_file() and not (OUT / "brief-review.json").exists():
        review = load(review_path)
        if review["revision"] != m["revision"] or review["pilot"] != m["pilot"]:
            raise ValueError("Selection differs from the visually reviewed pilot")
        for key, brief in review["briefs"].items():
            save(OUT / "private" / key / "brief.json", brief)
        save(OUT / "brief-review.json", review["notes"])
    pending = [
        r
        for r in m["tasks"]
        if (not pilot or r["task"] in m["pilot"])
        and not (OUT / "private" / r["task"] / "brief.json").exists()
    ]
    if not pending:
        return
    credentials()

    def guarded(batch):
        try:
            generate(batch)
        except (RuntimeError, ValueError, KeyError):
            if len(batch) == 1:
                raise
            for r in batch:
                generate([r])

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(guarded, [pending[i : i + 4] for i in range(0, len(pending), 4)]))
