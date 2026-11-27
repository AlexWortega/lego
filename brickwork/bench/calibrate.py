"""Score predictable perturbations of a small connected landmark through the real evaluator."""

from concurrent.futures import ThreadPoolExecutor
from PIL import Image
from .corpus import OUT, save
from .scoring import inspect, judge


def calibrate():
    p = OUT / "calibration"
    p.mkdir(parents=True, exist_ok=True)
    b = dict(
        brief="Build a little red tower on a long blue plinth, with a contrasting white stripe halfway up and a tall yellow beacon on top.",
        checks=[
            {"criterion": s}
            for s in [
                "Long blue horizontal plinth",
                "One tall narrow red tower rising centrally",
                "White stripe halfway up the tower",
                "Tall bright yellow beacon on top",
                "Tower and plinth meet",
            ]
        ],
    )

    def part(n, c, x, y):
        return f"1 {c} {x} {y} 0 1 0 0 0 1 0 0 0 1 {n}.dat"

    def fixture(kind):
        lines = [part("3009", 2 if kind == "recolour" else 1, 0, 0)]
        for i, c in enumerate([4, 4, 15, 4, 4, 14, 14], 1):
            if kind == "missing" and c == 14:
                continue
            lines.append(
                part(
                    "3004",
                    2 if kind == "recolour" else c,
                    0,
                    -24 * i - (8 if kind == "detached" else 0),
                )
            )
        path = p / (kind + ".ldr")
        path.write_text("\n".join(lines) + "\n")
        return inspect(path, p / (kind + ".png"))

    data = {
        name: fixture(name) for name in ("original", "recolour", "missing", "detached")
    }
    Image.open(p / "original.png").crop((0, 0, 450, 340)).save(p / "reference.png")

    def evaluate(n):
        return n, judge(b, p / "reference.png", p / (n + ".png"))

    with ThreadPoolExecutor(max_workers=4) as pool:
        scores = dict(pool.map(evaluate, data))
    for n in data:
        scores[n]["geometry"] = data[n]
    scores["empty"] = {
        "brief_score": 0,
        "similarity_score": 0,
        "reason": "no submission",
    }
    save(p / "results.json", scores)
    assert (
        len(data["original"]["components"]) == 1
        and len(data["detached"]["components"]) == 2
    )
    assert (
        scores["original"]["brief_score"] > scores["missing"]["brief_score"]
        and scores["original"]["similarity_score"]
        > scores["recolour"]["similarity_score"]
    )
