"""Reference-side comparison of a submitted visual repair and its seed."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from tempfile import TemporaryDirectory
from pathlib import Path
import os
import shutil
from .azure import picture, structured
from .corpus import load, save

PAIR_PROMPT = """Image 1 is the target LEGO build. Images 2 and 3 are candidate A and B respectively. Consider only visible geometry and appearance. Compare both to the target on recognizable shape, proportions, and identifying details named in the supplied design notes. Credit only details which are visible in the target and candidate images. Ignore background, camera, lighting and rendering style. Pick the closer LEGO build overall, or tie if the difference is inconclusive. Return JSON with winner (A, B, or tie), evidence (a short concrete explanation of your choice) and remaining_gap (the most obvious mismatch between the winner and target)."""


def original_run(suite, seed):
    seen = set()
    while seed not in seen:
        seen.add(seed)
        parent = load(suite / seed / "protocol.json").get("refine_from")
        if not parent:
            return seed
        seed = parent
    raise ValueError("Cycle in the saved revision history")


def render_charger_pair(base, key, parent, *, save_blend=False):
    from brickwork.build import render
    from brickwork.inspection import read_model

    if key != "charger" or not (
        shutil.which("blender")
        or Path("/Applications/Blender.app/Contents/MacOS/Blender").is_file()
    ):
        return
    dest = base / key
    if not (dest / "model.ldr").is_file():
        return
    initial = original_run(base.parent, parent)
    # The Charger generators use +Z as their nose. Use the same studio and camera for both.
    for source, filename in (
        (base.parent / initial / key / "model.ldr", "seed-studio.png"),
        (dest / "model.ldr", "studio.png"),
    ):
        stamp = sha256(
            source.read_bytes() + b"charger-studio-v1:-1.46,1.05,.62"
        ).hexdigest()
        receipt = dest / (filename + ".sha256")
        keep_scene = save_blend and filename == "studio.png"
        scene_receipt = dest / "model.blend.sha256"
        if (
            (dest / filename).is_file()
            and receipt.is_file()
            and receipt.read_text() == stamp
            and (
                not keep_scene
                or (
                    (dest / "model.blend").is_file()
                    and scene_receipt.is_file()
                    and scene_receipt.read_text() == stamp
                )
            )
        ):
            continue
        model, _ = read_model(source.read_text(encoding="utf-8-sig"))
        with TemporaryDirectory(dir=dest) as tmp:
            out = Path(tmp) / "studio.png"
            render(model, out, camera_direction=(-1.46, 1.05, 0.62))
            os.replace(out, dest / filename)
            if keep_scene:
                os.replace(Path(tmp) / "model.blend", dest / "model.blend")
                scene_receipt.write_text(stamp)
        receipt.write_text(stamp)


def compare(base, key, seed_name, notes, *, against_parent=False):
    suite = base.parent
    original = original_run(suite, seed_name)
    if against_parent and seed_name == original:
        return
    if not against_parent:
        seed_name = original
    target = suite / "private" / key / "reference.png"
    seed = suite / seed_name / key / "views.png"
    revised = base / key / "views.png"
    if not (base / key / "model.ldr").is_file() or not revised.is_file():
        return
    studio = base / key / "studio.png"
    prior_studio = (
        suite / seed_name / key / "studio.png"
        if against_parent
        else base / key / "seed-studio.png"
    )
    view_set = "standard"
    if studio.is_file() and prior_studio.is_file():
        seed, revised = prior_studio, studio
        view_set = "matched studio view"
    stamp = sha256(PAIR_PROMPT.encode() + notes.encode())
    for path in (target, seed, revised):
        stamp.update(path.read_bytes())
    dest = (
        base
        / key
        / ("parent-comparison.json" if against_parent else "visual-comparison.json")
    )
    if dest.is_file() and load(dest).get("hash") == stamp.hexdigest():
        return load(dest)
    ref_image, old_image, new_image = map(picture, (target, seed, revised))

    def verdict(reverse):
        images = [new_image, old_image] if reverse else [old_image, new_image]
        result, _ = structured(
            "gpt-5.5",
            PAIR_PROMPT,
            [{"type": "input_text", "text": notes}, ref_image, *images],
            1800,
        )
        labels = (
            {"A": "revised", "B": "seed"} if reverse else {"A": "seed", "B": "revised"}
        )
        if result.get("winner") not in {"A", "B", "tie"} or not all(
            isinstance(result.get(k), str) and result[k].strip()
            for k in ("evidence", "remaining_gap")
        ):
            raise ValueError("Malformed visual comparison")
        return dict(
            order=[labels["A"], labels["B"]],
            preference=labels.get(result["winner"], "tie"),
            evidence=result["evidence"],
            remaining_gap=result["remaining_gap"],
        )

    with ThreadPoolExecutor(2) as pool:
        votes = list(pool.map(verdict, [False, True]))
    out = dict(
        hash=stamp.hexdigest(),
        judge="gpt-5.5",
        seed=seed_name,
        revised=base.name,
        views=view_set,
        votes=votes,
    )
    save(dest, out)
    return out


def write_page(base, key, title, seed_name, *, attribution=None):
    from html import escape

    dest = base / key
    suite = base.parent
    seed_name = original_run(suite, seed_name)
    seed = suite / seed_name / key
    old, new = (load(p / "score.json") for p in (seed, dest))
    pair_path = dest / "visual-comparison.json"
    sections = []
    for label, path, details in (
        ("Эталон", f"../../private/{key}/reference.png", ""),
        (
            "До правки",
            "seed-studio.png"
            if (dest / "seed-studio.png").exists()
            else f"../../{seed_name}/{key}/views.png",
            f"Сходство {old.get('similarity_score')} / 100",
        ),
        (
            "После правки",
            "studio.png" if (dest / "studio.png").exists() else "views.png",
            f"Сходство {new.get('similarity_score')} / 100",
        ),
    ):
        sections.append(
            f'<figure><h2>{label}</h2><a href="{path}"><img src="{path}" alt="{label}"></a><figcaption>{details}</figcaption></figure>'
        )
    pairs = ""
    if pair_path.is_file():
        comparison = load(pair_path)
        count = sum(v["preference"] == "revised" for v in comparison["votes"])
        pairs = f' GPT-5.5 выбрал доработку в {count} из {len(comparison["votes"])} предъявлений с перестановкой изображений. <a href="visual-comparison.json">Обоснования</a>.'
    parent_path = dest / "parent-comparison.json"
    if parent_path.is_file():
        comparison = load(parent_path)
        count = sum(v["preference"] == "revised" for v in comparison["votes"])
        pairs += f' При сравнении с промежуточной версией {escape(comparison["seed"])} доработка получила {count} из {len(comparison["votes"])} голосов. <a href="parent-comparison.json">Обоснования</a>.'
    geometry = new.get("geometry", {})
    audit = load(dest / "mechanics.json")
    inside = ""
    if (dest / "exploded.html").is_file():
        inside = '<p><b><a href="exploded.html">Разобрать Charger в 3D · V8, дифференциал и крепления</a></b></p>'
    scoring = ""
    grades = new.get("judge", {}).get("similarity", {})
    if grades:
        names = {
            "silhouette": "силуэт",
            "proportions": "пропорции",
            "composition": "компоновка",
            "colours": "цвета",
        }
        marks = ", ".join(f"{names[k]} {grades[k]['score']}/4" for k in names)
        scoring = f"<details><summary>Как считается оценка</summary><p>GPT-5.5 сравнивает четыре ракурса с эталоном. У этой версии {marks}. Итог сходства равен сумме баллов, делённой на 16 и умноженной на 100. По отдельному списку требований к описанию модель получила {new['brief_score']}/100.</p></details>"
    if "connections" in audit and geometry.get("components"):
        c = audit["connections"]
        largest = max(geometry["components"])
        drivetrain = (
            "проверка пройдена"
            if audit["crank_to_both_tyres"]
            else "цепь не подтверждена"
        )
        scoring += f"<p>Привод до обеих задних шин — {drivetrain}. В крупнейшей группе по разъёмам {largest} из {c['part_count']} деталей ({largest / c['part_count']:.1%}). Без распознанного крепления — {c['isolated_count']}. Эти проверки учитываются отдельно от сходства.</p>"
    links = " · ".join(
        f'<a href="{path}">{label}</a>'
        for path, label in (
            ("model.ldr", "Модель LDraw"),
            ("views.png", "Четыре оценённых ракурса"),
            ("mechanics.json", "Проверка механизма"),
            ("score.json", "Оценка по четырём ракурсам"),
            ("car.py", "Генератор модели"),
            ("repair-report.json", "История доработки"),
            ("connections.json", "Граф креплений"),
            ("connection-controls.json", "Контрольные поломки"),
            ("../public-notes.txt", "Описание исправлений"),
        )
        if (dest / path).exists()
    )
    style = "body{font:16px/1.5 system-ui;color:#182825;background:#fafbf9;margin:36px auto;max-width:1680px;padding:0 24px}main{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr))}figure{margin:0}img{width:100%;aspect-ratio:5/4;object-fit:contain;background:#eceeec}h1{font-size:clamp(26px,4vw,40px);margin:0}h2{font-size:18px;margin-bottom:6px}a{color:#176454}nav{margin-top:22px}figcaption{font-variant-numeric:tabular-nums}"
    provenance = (
        attribution
        or "Sol получил предыдущую сборку и текстовые замечания по внешности. Эталон использовал оценщик."
    )
    page = f'<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(title)}</title><style>{style}</style><h1>{escape(title)}</h1><p>{escape(provenance)}</p>{inside}<main>{"".join(sections)}</main><nav>{links}</nav>{scoring}<p>Сходство оценено по четырём стандартным ракурсам.{pairs}</p><p>В модели {geometry.get("pieces", "—")} деталей. Геометрическая проверка механизма — {"пройдена" if audit["verified"] else "не пройдена"}. BrickLayer отметил {geometry.get("collisions", "—")} пересечений. Физическую сборку не проверяли.</p></html>'
    (dest / "comparison.html").write_text(page)
