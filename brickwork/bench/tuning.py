"""Run a named, reference-blind refinement experiment on frozen pilot briefs."""

import asyncio
import fcntl
import hashlib
import html
import os
import re
import shutil
from pathlib import Path
from statistics import mean

from .azure import credentials
from .corpus import OUT, load, save, select
from .runner import IMAGE, docker, preflight, run_one
from .scoring import score


def comparison(keys, directory, sources):
    base = OUT / directory
    entries = []
    cards = []
    for key in keys:
        dest = base / key
        result = load(dest / "result.json")
        scores = {}
        for name, folder in (
            ("baseline", OUT / "runs" / key),
            ("draft", base / "drafts" / key),
            ("final", dest),
        ):
            if (folder / "score.json").is_file():
                scores[name] = load(folder / "score.json")
        baseline = OUT / "runs" / key / "result.json"
        old = load(baseline) if baseline.is_file() else {}
        item = dict(
            task=key,
            title=sources[key]["title"],
            reason=result["reason"],
            baseline_seconds=old.get("wall_seconds"),
            seconds=result["wall_seconds"],
            calls=result["tool_calls"],
            baseline_calls=old.get("tool_calls"),
            distinct_images_sent=result["distinct_images_sent"],
            first_image_seconds=result["first_image_seconds"],
        )
        for name in ("baseline", "draft", "final"):
            item[name] = {
                m: scores.get(name, {}).get(m)
                for m in ("brief_score", "similarity_score")
            }
            geometry = scores.get(name, {}).get("geometry")
            if geometry:
                item[name].update(
                    pieces=geometry["pieces"],
                    collisions=geometry["collisions"],
                    components=len(geometry["components"]),
                )
        entries.append(item)
        images = []
        for label, path in (
            ("Эталон", OUT / "private" / key / "reference.png"),
            ("Первый пилот", baseline.parent / "views.png"),
            ("Черновик", base / "drafts" / key / "views.png"),
            ("После доработки", dest / "views.png"),
        ):
            src = html.escape(os.path.relpath(path, base), quote=True)
            picture = (
                f'<a href="{src}"><img loading="lazy" src="{src}"></a>'
                if path.exists()
                else "—"
            )
            images.append(f"<figure>{picture}<figcaption>{label}</figcaption></figure>")
        seq = " → ".join(
            str(
                item[name]["similarity_score"]
                if item[name]["similarity_score"] is not None
                else "—"
            )
            for name in ("baseline", "draft", "final")
        )
        files = [f for f in sorted((dest / "workspace").glob("*.py")) if f.is_file()]
        links = (
            [f'<a href="{key}/model.ldr">Скачать модель</a>']
            if (dest / "model.ldr").is_file()
            else []
        )
        links.extend(
            f'<a href="{key}/workspace/{html.escape(f.name, quote=True)}">{html.escape(f.name)}</a>'
            for f in files
        )
        revisions = sorted((dest / "workspace/revisions").glob("*.ldr"))
        item["revisions"] = [f.stem for f in revisions]
        for f in revisions:
            links.append(
                f'<a href="{key}/workspace/revisions/{html.escape(f.name, quote=True)}">{html.escape(f.stem)}.ldr</a>'
            )
        downloads = " · ".join(links)
        final = item["final"]
        geometry_text = (
            f"{final['pieces']} деталей · {final['collisions']} пересечений · {final['components']} компонент"
            if "pieces" in final
            else "Геометрия недоступна"
        )
        cards.append(
            f'<article><h2>{html.escape(item["title"])}</h2><div>{"".join(images)}</div><p>Сходство / 100 · {seq} (первый пилот → черновик → финал)</p><p>{item["seconds"]:.0f} с · {item["calls"]} вызовов · {item["distinct_images_sent"]} разных изображений передано модели · <a href="{key}/score.json">Оценка</a> · <a href="{key}/trace.jsonl">Трасса</a></p><p>{geometry_text}</p><p>{downloads}</p></article>'
        )
    summary = {"tasks": entries, "planned": len(keys)}
    for method in ("baseline", "draft"):
        for metric in ("similarity_score", "brief_score"):
            paired = [
                (r[method][metric], r["final"][metric])
                for r in entries
                if None not in (r[method][metric], r["final"][metric])
            ]
            summary[f"{method}_to_final_{metric}"] = dict(
                n=len(paired),
                before=mean(a for a, b in paired) if paired else None,
                after=mean(b for a, b in paired) if paired else None,
                delta=mean(b - a for a, b in paired) if paired else None,
            )
    times = [
        (r["baseline_seconds"], r["seconds"])
        for r in entries
        if r["baseline_seconds"] is not None
    ]
    summary["baseline_to_final_seconds"] = dict(
        n=len(times),
        before=mean(a for a, b in times) if times else None,
        after=mean(b for a, b in times) if times else None,
    )
    save(base / "comparison.json", summary)
    (base / "gallery.html").write_text(
        '<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>LEGO · Сравнение версий</title><style>body{max-width:1400px;margin:36px auto;padding:0 20px;font:16px/1.45 system-ui;color:#22332e}article{border-top:1px solid #bbb}article div{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:8px}figure{margin:0}img{width:100%;height:235px;object-fit:contain;background:#eef0f1}a{color:#00685b}</style><h1>Доработка LEGO по описанию</h1><a href="comparison.json">Парные метрики</a> · <a href="protocol.json">Условия прогона</a>'
        + "".join(cards)
        + "</html>"
    )
    return summary


async def tune(args):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", args.name):
        raise ValueError(
            "Use a short experiment name containing letters, digits, underscores or hyphens"
        )
    data = select()
    directory = Path("experiments") / args.name
    base = OUT / directory
    base.mkdir(parents=True, exist_ok=True)
    with (base / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError(f"Experiment {args.name} is already running") from exc
        path = base / "protocol.json"
        previous = load(path) if path.is_file() else {}
        keys = list(dict.fromkeys(args.task or previous.get("tasks", data["pilot"])))
        if any(k not in data["pilot"] for k in keys):
            raise ValueError("Tuning tasks must come from the development pilot")
        args.max_calls = args.max_calls or previous.get("max_calls", 72)
        args.minutes = args.minutes or previous.get("minutes", 20)
        args.draft_only = args.draft_only or previous.get("draft_only", False)
        args.effort = args.effort or previous.get("model_reasoning_effort", "high")
        return await run_trials(args, data, keys, directory, base)


async def run_trials(args, data, keys, directory, base):
    path = base / "protocol.json"
    if path.exists():
        image = load(path)["image"]
    else:
        image = (
            (await docker("image", "inspect", "--format", "{{.Id}}", IMAGE))
            .decode()
            .strip()
        )
    protocol = dict(
        image=image,
        solver="gpt-6.2-sol",
        judge="gpt-5.5",
        model_reasoning_effort=args.effort,
        revision=data["revision"],
        max_calls=args.max_calls,
        minutes=args.minutes,
        tasks=keys,
        brief_hashes={
            k: hashlib.sha256(
                load(OUT / "private" / k / "brief.json")["brief"].encode()
            ).hexdigest()
            for k in keys
        },
    )
    if args.draft_only:
        protocol["draft_only"] = True
    if path.is_file() and load(path) != protocol:
        raise ValueError(
            "Experiment settings differ; choose a new name to keep both results"
        )
    if any(not (base / key / "result.json").exists() for key in keys):
        credentials()
        await preflight(image)
        # Keep the content address available after the current scaffold tag is rebuilt.
        await docker(
            "image", "tag", image, "brickwork-sol:pinned-" + image.split(":")[-1][:20]
        )
    save(path, protocol)
    sem = asyncio.Semaphore(args.jobs)

    async def trial(key):
        await run_one(
            key,
            sem,
            directory,
            image=image,
            max_calls=args.max_calls,
            minutes=args.minutes,
            refine=True,
            draft_only=args.draft_only,
            effort=args.effort,
        )
        dest = base / key
        await asyncio.to_thread(score, key, directory)
        if (dest / "draft.ldr").is_file():
            draft = base / "drafts" / key
            draft.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest / "draft.ldr", draft / "model.ldr")
            save(draft / "result.json", dict(task=key, artifact="model.ldr"))
            if (
                (dest / "model.ldr").exists()
                and (dest / "draft.ldr").read_bytes()
                == (dest / "model.ldr").read_bytes()
                and (dest / "views.png").exists()
            ):
                shutil.copy2(dest / "views.png", draft / "views.png")
                shutil.copy2(dest / "score.json", draft / "score.json")
            else:
                await asyncio.to_thread(score, key, directory / "drafts")
        print(
            f"{key}: {load(dest / 'result.json')['reason']}, similarity {load(dest / 'score.json')['similarity_score']}",
            flush=True,
        )

    await asyncio.gather(*(trial(k) for k in keys))
    summary = comparison(keys, directory, {r["task"]: r for r in data["tasks"]})
    print(base / "gallery.html")
    return summary
