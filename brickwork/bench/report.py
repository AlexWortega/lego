"""Compact human-readable pilot results and links to evidence."""

from .corpus import OUT, load, select


def write(keys, summary):
    sources = {r["task"]: r for r in select()["tasks"]}
    lines = [
        "# Codex + GPT‑6.2‑Sol · LEGO",
        "",
        f"Попыток: {summary['attempts']} из {summary['planned']}. Получено моделей: {summary['artifacts']}.",
        "",
        "Оценки усредняются по заданиям. Пустая или нечитаемая сборка получает ноль. Ошибка оценщика указывается отдельно.",
        "",
        "| Постройка | Лайки | Эталон, деталей | Сборка, деталей | Бриф / 100 | Сходство / 100 | Пересечения | Компоненты | Вызовы ./lego¹ | Остановка |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for k in keys:
        d = OUT / "runs" / k
        if not (d / "result.json").exists():
            continue
        r = load(d / "result.json")
        s = load(d / "score.json") if (d / "score.json").exists() else {}
        g = s.get("geometry", {})
        src = sources[k]
        title = src["title"].replace("|", " / ").replace("\n", " ")
        link = f"[{title}](runs/{k}/result.json)"
        lines.append(
            "| "
            + " | ".join(
                map(
                    str,
                    [
                        link,
                        src["likes"],
                        src["parts"],
                        g.get("pieces", "—"),
                        s.get("brief_score", "—"),
                        s.get("similarity_score", "—"),
                        g.get("collisions", "—"),
                        len(g["components"]) if g else "—",
                        r.get("shell_commands_using_lego", 0),
                        r["reason"],
                    ],
                )
            )
            + " |"
        )
    lines += [
        "",
        "¹ Число завершённых shell-команд, содержащих обращение к ./lego. Одна команда может вызывать CLI несколько раз.",
        "",
        "Инфраструктурные повторы сохраняются отдельно. Сборки, оставленные к моменту исчерпания лимита инструментов, оцениваются в том виде, в котором их записал агент.",
        "",
        "[Галерея](gallery.html) · [Полные метрики](summary.json) · [Калибровка](calibration/results.json) · [Тарифы Azure](pricing.json)",
    ]
    (OUT / "results.md").write_text("\n".join(lines) + "\n")
