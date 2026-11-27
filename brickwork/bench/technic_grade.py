"""Grade the linkage in a final submission and compare matched Technic runs."""

from collections import Counter
import fcntl
from hashlib import sha256
from html import escape
from itertools import combinations
import json
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from brickwork.connections import analyze_connections, summary as connection_summary
from brickwork.inspection import read_model
from brickwork.mechanism import compact, analyze_mechanism, SPUR, WORMS
from .corpus import load, save, ROOT
from .technic import CASES

FIXTURES = ROOT / "tools/bench/technic-controls"


def criteria(key, m):
    gears = {g["index"]: g for g in m["gears"]}
    if key == "compound":
        teeth = Counter(SPUR.get(g["part"]) for g in gears.values())
        pairs = [
            set(pair)
            for pair in m["spur_meshes"]
            if {SPUR[gears[i]["part"]] for i in pair} == {8, 24}
        ]
        trains = m["compound_trains"]
        return {
            "Две шестерни на 8 и две на 24 зуба": min(teeth[8], teeth[24]) >= 2,
            "Две отдельные пары в зацеплении": any(
                a.isdisjoint(b) for a, b in combinations(pairs, 2)
            ),
            "Общий промежуточный вал и три разные оси": bool(trains),
            "Все три оси проходят через опоры": any(t["supported"] for t in trains),
        }
    if key == "worm":
        ids = {g["part"] for g in gears.values()}
        pairs = [p for p in m["worm_pairs"] if p["teeth"] == 24]
        return {
            "Червяк и колесо на 24 зуба": bool(ids & WORMS)
            and any(SPUR.get(n) == 24 for n in ids),
            "Перпендикулярные оси на рабочем расстоянии": bool(pairs),
            "Обе детали посажены на оси": any(p["keyed"] for p in pairs),
            "Обе оси имеют опоры": any(p["keyed"] and p["supported"] for p in pairs),
        }
    if key == "differential":
        # All checks must come from the same housing.
        names = (
            "Корпус с венцом на 28 зубьев",
            "Обе боковые шестерни в посадочных местах",
            "Сателлит на поперечной оси",
            "Независимые полуоси",
            "Ведущая шестерня на 20 зубьев в зацеплении",
        )
        observations = [
            (
                d["ring_seated"],
                d["both_sides"],
                bool(d["spider"]),
                d["independent_outputs"],
                bool(d["input_pinions"]) if d["pinion_check_supported"] else None,
            )
            for d in m["differentials"]
        ]
        best = max(
            observations, key=lambda row: row.count(True), default=(False,) * len(names)
        )
        return dict(zip(names, best, strict=True))
    e = m["engine"]
    return {
        "Восемь цилиндров, поршней и шатунов": min(
            e["cylinders"], e["pistons"], e["rods"]
        )
        >= 8,
        "Восемь шатунов соединены с поршнями в направляющих": e[
            "seated_rod_piston_cylinders"
        ]
        >= 8,
        "Восемь шатунов на общем коленвале с расчётным ходом": len(
            e["crank_linked_sliders"]
        )
        >= 8,
        "Два наклонных ряда по четыре рабочих цилиндра": e["two_banks_of_four"],
    }


def evaluate(key, path, sweep=False):
    if not path.is_file():
        return dict(verified=False, criteria={}, error="Файл модели отсутствует")
    model, warnings = read_model(path.read_text(encoding="utf-8-sig"))
    m = analyze_mechanism(model, warnings, sweep=sweep)
    checks = criteria(key, m)
    extra = {}
    if key == "charger":
        links = connection_summary(analyze_connections(model, m))
        extra["connections"] = links
        extra["crank_to_both_tyres"] = any(
            d["crank_to_both_tyres"] for d in links["differentials"]
        )
    return dict(
        verified=all(checks.values()) and not m["warnings"],
        criteria=checks,
        diagnostics=m,
        **extra,
    )


# Translate a single placement in each copy, preserving its part and colour inventory.
FAULTS = {
    "compound": [
        ("Мимо зацепления", "3648b", 0),
        ("Ошибка межосевого расстояния на 0,2 шипа", "3648b", 0, 2, 4),
        ("Сдвиг среднего вала", "3707", 1),
        ("Сдвиг выходного вала", "3707", 2),
    ],
    "worm": [
        ("Сдвиг червяка", "4716", 0),
        ("Лишние 0,2 шипа между осями", "4716", 0, 3, 4),
        ("Сдвиг входного вала", "3707", 0),
        ("Сдвиг выходного вала", "3707", 1),
    ],
    "differential": [
        ("Сдвиг сателлита", "6589", 0),
        ("Сателлит смещён на 0,2 шипа", "6589", 0, 2, 4),
        ("Сдвиг левой полуоси", "4519", 2),
        ("Сдвиг входной шестерни", "18575", 0),
    ],
    "charger": [
        ("Сдвиг поршня", "2851", 0),
        ("Смещение поршня вдоль коленвала на 0,2 шипа", "2851", 0, 4, 4),
        ("Сдвиг шатуна", "2852", 3),
        ("Разрыв средней шейки коленвала", "32062", 0),
    ],
}


def controls():
    rows = []
    with TemporaryDirectory() as tmp:
        changed = Path(tmp) / "fault.ldr"
        for key, faults in FAULTS.items():
            source = FIXTURES / f"{key}.ldr"
            rows.append(
                dict(
                    case=key,
                    name="Исходная сборка",
                    expected=True,
                    actual=evaluate(key, source)["verified"],
                )
            )
            for fault in faults:
                name, part, occurrence = fault[:3]
                coordinate, distance = fault[3:] or (3, 120)
                lines = source.read_text().splitlines()
                idx = [
                    i
                    for i, line in enumerate(lines)
                    if line.startswith("1 ") and line.split()[-1] == part + ".dat"
                ][occurrence]
                fields = lines[idx].split()
                fields[coordinate] = str(float(fields[coordinate]) + distance)
                lines[idx] = " ".join(fields)
                changed.write_text("\n".join(lines) + "\n")
                rows.append(
                    dict(
                        case=key,
                        name=name,
                        expected=False,
                        actual=evaluate(key, changed)["verified"],
                    )
                )
    return rows


def commands(path):
    count = 0
    if path.is_file():
        for line in path.read_text().splitlines():
            event = json.loads(line).get("event", {})
            item = event.get("item", {})
            if (
                event.get("type") == "item.completed"
                and item.get("type") == "command_execution"
                and "./lego mechanism " in item["command"]
            ):
                count += 1
    return count


def result_row(base, key):
    dest = base / key
    result = load(dest / "result.json")
    score = load(dest / "score.json")
    try:
        mechanics = evaluate(key, dest / "model.ldr", sweep=key in {"compound", "worm"})
    except (ValueError, KeyError, OSError) as exc:
        mechanics = dict(verified=False, criteria={}, error=str(exc))
    drafts = []
    initial = dest / "draft.ldr"
    if initial.is_file():
        try:
            draft = evaluate(key, initial)
        except (ValueError, KeyError, OSError) as exc:
            mechanics["first_draft"] = dict(verified=False, error=str(exc))
        else:
            mechanics["first_draft"] = dict(
                verified=draft["verified"],
                criteria=draft["criteria"],
                diagnostics=compact(draft["diagnostics"]),
            )
    if not result["artifact"]:
        for p in sorted((dest / "workspace/revisions").glob("*.ldr")):
            try:
                draft = evaluate(key, p)
            except (ValueError, KeyError, OSError):
                continue
            drafts.append(
                dict(
                    path=p.relative_to(dest).as_posix(),
                    parts=draft["diagnostics"]["parts"],
                    verified=draft["verified"],
                )
            )
        mechanics["unsubmitted_revisions"] = drafts
    save(dest / "mechanics.json", mechanics)
    geo = score.get("geometry", {})
    return dict(
        case=key,
        verified=mechanics["verified"],
        checks=mechanics["criteria"],
        crank_to_both_tyres=mechanics.get("crank_to_both_tyres"),
        reason=result["reason"],
        similarity=score.get("similarity_score"),
        brief=score.get("brief_score"),
        judge_error=score.get("judge_error"),
        calls=result["tool_calls"],
        mechanism_commands=commands(dest / "trace.jsonl"),
        first_draft_verified=mechanics.get("first_draft", {}).get("verified"),
        unsubmitted_revisions=drafts,
        tooth_sweep_flags=[
            len(p["flagged_degrees"])
            for p in mechanics.get("diagnostics", {})
            .get("tooth_sweep", {})
            .get("pairs", [])
        ],
        seconds=result["wall_seconds"],
        parts=geo.get("pieces"),
        contacts=geo.get("collisions"),
        components=len(geo["components"]) if geo else None,
        one_component_no_contacts=bool(
            geo
            and not geo["collisions"]
            and len(geo["components"]) == 1
            and not geo["warnings"]
        ),
        model_sha256=sha256((dest / "model.ldr").read_bytes()).hexdigest()
        if result["artifact"]
        else None,
    )


def report(base):
    protocol = load(base / "protocol.json")
    keys = protocol.get("tasks", CASES)
    rows = [result_row(base, k) for k in keys]
    visual = [r["similarity"] for r in rows if r["similarity"] is not None]
    submitted_visual = [
        r["similarity"]
        for r in rows
        if r["model_sha256"] and r["similarity"] is not None
    ]
    summary = dict(
        planned=len(keys),
        audit_sha256=sha256(
            (ROOT / "brickwork/mechanism.py").read_bytes() + Path(__file__).read_bytes()
        ).hexdigest(),
        references_sha256={
            k: sha256(
                (base.parent / "private" / k / "reference.png").read_bytes()
            ).hexdigest()
            for k in keys
        },
        submitted=sum(bool(r["model_sha256"]) for r in rows),
        verified=sum(r["verified"] for r in rows),
        verified_one_component_no_contacts=sum(
            r["verified"] and r["one_component_no_contacts"] for r in rows
        ),
        mean_similarity=mean(visual) if visual else None,
        mean_similarity_submitted=mean(submitted_visual) if submitted_visual else None,
        submitted_visual_denominator=len(submitted_visual),
        visual_denominator=len(visual),
        mean_calls=mean(r["calls"] for r in rows),
        mean_seconds=mean(r["seconds"] for r in rows),
        cases=rows,
    )
    if "refine_from" in protocol:
        from .visual_repair import write_page

        summary["refine_from"] = protocol["refine_from"]
        for r in rows:
            if r["model_sha256"] and (base / r["case"] / "views.png").is_file():
                write_page(
                    base, r["case"], CASES[r["case"]][0], protocol["refine_from"]
                )
    with (base.parent / ".reports.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        control_rows = controls()
        save(base.parent / "controls/results.json", control_rows)
        if any(r["expected"] != r["actual"] for r in control_rows):
            raise ValueError("Technic verifier failed its control models")
        save(base / "summary.json", summary)
        gallery(base.parent)
    return summary


def gallery(suite):
    ordered = sorted(
        suite.glob("*/summary.json"),
        key=lambda p: (p.parent.name not in {"baseline", "guided"}, p.parent.name),
    )
    runs = {p.parent.name: load(p) for p in ordered}
    cards = []
    for key, (title, *_) in CASES.items():
        source = load(suite / "private" / key / "source.json")
        url = source.get("source") or source["source_url"]
        figures = [
            f'<figure><a href="private/{key}/reference.png"><img src="private/{key}/reference.png" alt="Эталон"></a><figcaption><a href="{escape(url, quote=True)}">Оригинал</a></figcaption></figure>'
        ]
        for name, summary in runs.items():
            r = next((row for row in summary["cases"] if row["case"] == key), None)
            if r is None:
                continue
            loc = f"{name}/{key}"
            photo = (
                f'<a href="{loc}/views.png"><img src="{loc}/views.png" alt="Четыре ракурса"></a>'
                if (suite / loc / "views.png").is_file()
                else ""
            )
            verdict = "Цепь подтверждена" if r["verified"] else "Цепь не подтверждена"
            details = "".join(
                f"<li>{'✓' if v else '?' if v is None else '×'} {escape(k)}</li>"
                for k, v in r["checks"].items()
            )
            if r.get("crank_to_both_tyres") is not None:
                mark = "✓" if r["crank_to_both_tyres"] else "×"
                details += f"<li>{mark} Цепь от коленвала до обеих задних шин</li>"
            links = f'<a href="{loc}/mechanics.json">Геометрия узла</a> · <a href="{loc}/score.json">Оценка судьи</a>'
            flags = r.get("tooth_sweep_flags")
            if flags:
                counts = ", ".join(f"{x}/25" for x in flags)
                links = (
                    f"<p>Положения с пересечением зубьев для каждой пары — {counts}.</p>"
                    + links
                )
            if r["model_sha256"]:
                links += f' · <a href="{loc}/model.ldr">LDraw</a>'
            if (
                summary.get("refine_from")
                and (suite / loc / "comparison.html").is_file()
            ):
                links += f'<p><a href="{loc}/comparison.html">Эталон, до и после правки</a></p>'
            for draft in r.get("unsubmitted_revisions", []):
                url = escape(draft["path"], quote=True)
                links += f'<p>Сохранённый черновик, {draft["parts"]} деталей · <a href="{loc}/{url}">LDraw</a></p>'
            if name == "guided":
                repair_dir = suite / "repairs" / key
                if (repair_dir / "report.json").is_file():
                    repair = load(repair_dir / "report.json")
                    if repair.get("source_sha256") == r["model_sha256"]:
                        links += f'<p>Последующая правка фазы на {repair["shift_degrees"]:g}°. Пересечения зубьев пропали во всех {repair["samples"]} положениях. <a href="repairs/{key}/model.ldr">Исправленная модель</a> · <a href="repairs/{key}/report.json">Замеры</a></p>'
            figures.append(
                f"<figure>{photo}<figcaption><b>{escape(name)} · {verdict}</b><br>Сходство {r['similarity'] if r['similarity'] is not None else '—'}/100 · пересечения {r['contacts'] if r['contacts'] is not None else '—'} · компоненты {r['components'] if r['components'] is not None else '—'}<br>{escape(r['reason'])} · {r['calls']} вызовов · {r['seconds']:.0f} с<ul>{details}</ul>{links}</figcaption></figure>"
            )
        repair = suite / "repairs" / key
        repair_link = ""
        if (repair / "comparison.html").is_file():
            repair_link = f'<p><a href="repairs/{key}/comparison.html">Доработка Codex по эталону · посмотреть до и после</a></p>'
        cards.append(
            f"<article><h2>{escape(title)}</h2>{repair_link}<div>{''.join(figures)}</div></article>"
        )
    summaries = []
    for name, s in runs.items():
        label = {
            "baseline": "Базовая сборка",
            "guided": "С проверкой механизма",
            "checkpoint": "Отдельный повтор с ранней сборкой",
        }.get(name, name)
        sim = f"{s['mean_similarity']:.1f}" if s["mean_similarity"] is not None else "—"
        summaries.append(
            f'<tr><td><a href="{name}/summary.json">{escape(label)}</a></td><td>{s["submitted"]}/{s["planned"]}</td><td>{s["verified"]}/{s["planned"]}</td><td>{sim}</td><td>{s["mean_seconds"]:.0f} с</td></tr>'
        )
    table = (
        '<div class="scroll"><table><thead><tr><th>Режим</th><th>Сдано</th><th>Цепь подтверждена</th><th>Сходство / 100</th><th>Среднее время</th></tr></thead><tbody>'
        + "".join(summaries)
        + "</tbody></table></div>"
    )
    style = "body{max-width:1450px;margin:40px auto;padding:0 22px;font:16px/1.45 system-ui;color:#243430}a{color:#075c54}.scroll{overflow-x:auto}table{border-collapse:collapse}th,td{text-align:left;padding:6px 18px 6px 0;border-bottom:1px solid #d9dedc}article{border-top:1px solid #bbc7c3;margin-top:24px}article div{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,280px),1fr));gap:18px}figure{margin:0}img{width:100%;height:210px;object-fit:contain;background:#f2f4f3}figcaption{margin-top:6px}ul{padding-left:20px}"
    (suite / "gallery.html").write_text(
        '<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Калибровка Technic</title><style>'
        + style
        + "</style><h1>Механизмы LEGO Technic</h1><p>GPT-6.2-Sol собирал по тексту. Сходство оценивал GPT-5.5 по скрытому изображению. Цепь проверяется по положениям деталей в LDraw. Для V8 проверен ход поршней на полном обороте. Передача от колёс к двигателю, нагрузка и зазоры в движении требуют отдельной проверки.</p>"
        + table
        + '<p><a href="controls/results.json">Контрольные сборки и поломки</a></p>'
        + "".join(cards)
        + "</html>"
    )
