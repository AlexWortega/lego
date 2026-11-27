"""Agent-facing catalog, source selection, reference retrieval and validated builds."""

import argparse
import csv
import json
import os
import signal
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from brickwork import catalog


def rows(records, fmt):
    records = [dict(r) for r in records]
    if fmt == "json":
        print(json.dumps(records, ensure_ascii=False, indent=2))
    elif records:
        writer = csv.DictWriter(
            sys.stdout,
            records[0],
            delimiter="\t" if fmt == "tsv" else ",",
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(records)


def positive(value):
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("Expected a positive integer")
    return n


def run_bounded(argv, seconds):
    """Supervise the full CLI job, including native solvers, user Python and Blender."""
    env = os.environ.copy()
    env["_BRICKWORK_CLI_WORKER"] = "1"
    proc = subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), *argv],
        env=env,
        start_new_session=os.name == "posix",
    )
    try:
        return proc.wait(timeout=seconds)
    except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
        if os.name == "posix":
            # Let the exporter's temporary-directory contexts close before hard-killing a stuck native call.
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=1)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                pass
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            proc.kill()
        proc.wait()
        if isinstance(exc, KeyboardInterrupt):
            return 130
        print(
            f"lego: {argv[0]} exceeded --timeout {seconds}s and was stopped.",
            file=sys.stderr,
        )
        return 124


def main():
    if sys.argv[1:2] == ["bench"]:
        from brickwork.bench.cli import main as benchmark

        return benchmark(sys.argv[2:])
    cli = argparse.ArgumentParser(prog="lego", description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)

    def command(name, desc):
        return sub.add_parser(name, help=desc, description=desc)

    command("bench", "Prepare, run and score the text-to-LEGO benchmark (bench --help)")
    sync = command("sync", "Download the Rebrickable catalog and write data/parts.csv")
    sync.add_argument(
        "--refresh", action="store_true", help="Fetch a fresh snapshot of every table"
    )
    sets = command("sets", "Find set numbers, names and inventory versions")
    parts = command("parts", "Search the full catalog by number, name or category")
    part = command(
        "part", "Inspect one part's alignment, physical bounds and attachment types"
    )
    part.add_argument("number", metavar="PART")
    part.add_argument(
        "--connectors",
        action="store_true",
        help="Include exact local positions and axes",
    )
    for p in (sets, parts):
        p.add_argument("query")
    sources = command(
        "sources",
        "Find sets containing a part, including bundled sets and minifigs (first inventory version, regular stock)",
    )
    sources.add_argument("part")
    sources.add_argument("--color", type=int, help="Rebrickable color ID")
    inv = command("inventory", "Pool exact part/color quantities from selected sets")
    inv.add_argument("--part", help="Filter to one exact Rebrickable part number")
    inv.add_argument(
        "--usable", action="store_true", help="Require mapped geometry and color"
    )
    check = command("check", "Audit a local BrickLayer Python design or an LDraw build")
    build = command(
        "build", "Export a validated LDraw model, BOM, report and optional PNG"
    )
    for p in (check, build):
        p.add_argument(
            "design",
            type=Path,
            help="Saved project directory, voxel .json, trusted .py with build(stock), or .ldr / .mpd",
        )
        p.add_argument(
            "--order",
            action="store_true",
            help="Require every flattened part after the first to connect to an earlier part",
        )
        p.add_argument(
            "--solve-seconds",
            type=positive,
            default=30,
            help="Search budget for voxel JSON (default: 30)",
        )
        p.add_argument(
            "--timeout",
            type=positive,
            default=600,
            help="Time limit for the whole command in seconds (default: 600)",
        )
        p.add_argument(
            "--format",
            choices=("summary", "json"),
            help="Default: summary for a project directory or terminal, JSON for piped files",
        )
    build.add_argument(
        "--out", type=Path, help="Output directory (default: builds/NAME-content-hash)"
    )
    build.add_argument(
        "--render",
        action="store_true",
        help="Create preview.png and a Blender scene with an assembly timeline",
    )
    for p in (check, build, inv):
        p.add_argument(
            "--set",
            dest="sets",
            action="append",
            required=p is inv,
            metavar="SET[@VERSION][*COPIES]",
            help="Repeat or separate sets with commas. Quote selections containing *. Saved projects remember their selection.",
        )
        p.add_argument(
            "--spares",
            action="store_true",
            help="Include spare pieces in the selected stock",
        )
    command(
        "refs-sync",
        "Index reference models and official part references from the pinned private dataset",
    )
    refs = command(
        "refs",
        "Search paired Mecabricks references by title, model ID or official part reference",
    )
    refs.add_argument("query", nargs="?", default="")
    refs.add_argument("--part", help="Official Mecabricks library reference, e.g. 3001")
    pair = command(
        "reference", "Extract an original model JSON, thumbnail and source metadata"
    )
    pair.add_argument("model_id")
    pair.add_argument("--out", type=Path, required=True)
    for p in (sets, parts, sources, refs):
        p.add_argument("--limit", type=positive, default=20)
    for p in (sets, parts, sources, inv, refs):
        p.add_argument("--format", choices=("tsv", "json", "csv"), default="tsv")
    palette = command(
        "palette",
        "Batch search mesh-backed parts, raw LDraw bounds and stocked LDraw colour IDs",
    )
    palette.add_argument("queries", nargs="+", metavar="ID_OR_WORDS")
    palette.add_argument(
        "--connectors",
        action="store_true",
        help="Include raw LDraw connector positions and unit axes",
    )
    palette.add_argument("--limit", type=positive, default=3, help="Matches per query")
    preview = command(
        "preview", "Render a working LDraw model without the full geometry audit"
    )
    preview.add_argument("model", type=Path, nargs="?", default=Path("model.ldr"))
    preview.add_argument("--out", type=Path, default=Path("preview.png"))
    preview.add_argument(
        "--angle",
        type=float,
        nargs=2,
        metavar=("YAW", "ELEVATION"),
        help="One view in degrees; yaw zero looks from +Z",
    )
    preview.add_argument(
        "--save",
        metavar="NAME",
        help="Save this model and image in revisions/ next to the model",
    )
    keep = command(
        "keep", "Promote a saved preview revision to the submitted LDraw model"
    )
    keep.add_argument("name", metavar="REVISION")
    keep.add_argument(
        "--model",
        type=Path,
        default=Path("model.ldr"),
        help="Model next to the revisions/ folder",
    )
    links = command("connections", "Trace physical connector mates and the crank-to-wheel path")
    links.add_argument("model", type=Path)
    links.add_argument("--part", type=int, help="Inspect direct mates of a 1-based placement")
    links.add_argument("--full", action="store_true", help="Include every connector pair and component")
    mechanism = command(
        "mechanism",
        "Inspect keyed shafts, gear pairs, differential internals and crank-slider joints",
    )
    mechanism.add_argument("model", type=Path)
    mechanism.add_argument(
        "--sweep",
        action="store_true",
        help="Rotate meshing gears through one tooth cycle and check the two tooth meshes at 25 positions",
    )
    mechanism.add_argument(
        "--compact",
        action="store_true",
        help="Summarize the moving chains and omit individual shaft coordinates",
    )
    inspect_cmd = command(
        "inspect",
        "Check a free-palette LDraw assembly and optionally render four views",
    )
    inspect_cmd.add_argument("model", type=Path)
    inspect_cmd.add_argument("--views", type=Path)
    inspect_cmd.add_argument(
        "--issues",
        type=positive,
        help="Include up to N collision pairs and component locations in raw LDraw coordinates",
    )
    args = cli.parse_args()
    if args.command == "keep":
        from brickwork.preview import keep

        print(json.dumps(keep(args.name, args.model)))
        return 0
    if args.command == "connections":
        from brickwork.connections import connection_report, summary

        report = connection_report(args.model)
        result = summary(report, args.part)
        if args.full:
            result.update(report)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if args.command == "mechanism":
        from brickwork.mechanism import inspect_mechanism, compact

        result = inspect_mechanism(args.model, sweep=args.sweep)
        print(
            json.dumps(compact(result) if args.compact else result, ensure_ascii=False)
        )
        return 0
    if args.command == "preview":
        from brickwork.preview import preview

        print(json.dumps(preview(args.model, args.out, args.angle, args.save)))
        return 0
    if args.command == "inspect":
        from brickwork.inspection import inspect

        print(
            json.dumps(inspect(args.model, args.views, args.issues), ensure_ascii=False)
        )
        return 0
    if getattr(args, "sets", None):
        args.sets = [spec.strip() for group in args.sets for spec in group.split(",")]
    cmd = args.command
    if cmd in {"check", "build"}:
        if os.environ.pop("_BRICKWORK_CLI_WORKER", None) != "1":
            return run_bounded(sys.argv[1:], args.timeout)
        if os.name == "posix":
            signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(128 + signum))
    if cmd == "sync":
        catalog.sync(args.refresh)
        print(catalog.DATA / "parts.csv")
        return 0
    if cmd in {"refs-sync", "refs", "reference"}:
        from brickwork import references

        if cmd == "refs-sync":
            references.index()
            print(references.INDEX)
        elif cmd == "refs":
            rows(references.search(args.query, args.part, args.limit), args.format)
        else:
            print(
                json.dumps(
                    references.extract(args.model_id, args.out),
                    indent=2,
                    ensure_ascii=False,
                )
            )
        return 0
    with closing(catalog.connect()) as db:
        if cmd == "palette":
            print(
                json.dumps(
                    catalog.palette(db, args.queries, args.limit, args.connectors),
                    ensure_ascii=False,
                )
            )
        elif cmd == "sets":
            rows(catalog.search_sets(db, args.query, args.limit), args.format)
        elif cmd == "parts":
            rows(catalog.search_parts(db, args.query, args.limit), args.format)
        elif cmd == "part":
            print(
                json.dumps(
                    catalog.inspect_part(db, args.number, args.connectors), indent=2
                )
            )
        elif cmd == "sources":
            rows(
                catalog.source_sets(db, args.part, args.color, args.limit), args.format
            )
        else:
            if cmd == "inventory":
                stock = catalog.Stock(db, args.sets, args.spares)
                found = (
                    r
                    for r in stock.rows()
                    if (args.part is None or r["part_num"] == args.part)
                    and (not args.usable or (r["ldraw_id"] and r["sdk_color"]))
                )
                rows(found, args.format)
            else:
                from brickwork.build import (
                    audit,
                    export,
                    load_model,
                    project_model,
                    saved_stock,
                    summary,
                )

                path = project_model(args.design)
                if not path.is_file():
                    raise ValueError(f"Model file does not exist: {path}")
                specs, spares = (args.sets, False) if args.sets else saved_stock(path)
                stock = catalog.Stock(db, specs, args.spares or spares)
                model = load_model(path, stock, args.solve_seconds)
                report = audit(model, stock, check_order=args.order)
                fmt = args.format or (
                    "summary" if args.design.is_dir() or sys.stdout.isatty() else "json"
                )
                if cmd == "build" and report["valid"]:
                    dest = export(
                        model,
                        report,
                        args.out,
                        args.render,
                        stock=stock,
                        name=args.design.stem,
                        render_timeout=args.timeout,
                    )
                    print(str(dest.resolve()), file=sys.stderr)
                print(
                    summary(report)
                    if fmt == "summary"
                    else json.dumps(report, indent=2)
                )
                if not report["valid"]:
                    return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, sqlite3.Error, UserWarning) as exc:
        sys.exit(f"lego: {exc}")
