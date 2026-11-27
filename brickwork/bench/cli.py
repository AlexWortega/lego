import argparse
import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from .corpus import select


def main(argv):
    p = argparse.ArgumentParser(prog="./lego bench")
    cmd = p.add_subparsers(dest="command", required=True)
    prep = cmd.add_parser("prepare")
    prep.add_argument("--pilot-only", action="store_true")
    for name in ("run", "score"):
        sub = cmd.add_parser(name)
        sub.add_argument("--split", choices=("pilot", "holdout"), default="pilot")
        sub.add_argument("--jobs", type=int, default=4)
        if name == "run":
            sub.add_argument("--retry-infra", action="store_true")
        if name == "score":
            sub.add_argument(
                "--rates",
                type=float,
                nargs=4,
                metavar=("INPUT", "CACHED", "OUTPUT", "WRITE"),
            )
    from lego import positive

    tune = cmd.add_parser(
        "tune",
        help="Run and score a named iterative pilot without overwriting the primary runs",
    )
    tune.add_argument("--name", required=True)
    tune.add_argument(
        "--draft-only",
        action="store_true",
        help="Submit the first saved draft before spending additional model turns",
    )
    tune.add_argument(
        "--task",
        action="append",
        help="Frozen pilot task ID; repeat to choose a subset (default: all pilot tasks)",
    )
    tune.add_argument(
        "--max-calls",
        type=positive,
        help="Client tool budget (new experiment default: 72)",
    )
    tune.add_argument(
        "--minutes",
        type=positive,
        help="Wall-clock budget per task (new experiment default: 20 minutes)",
    )
    tune.add_argument("--jobs", type=positive, default=2)
    tune.add_argument(
        "--effort",
        choices=("low", "medium", "high"),
        help="Solver reasoning effort (new experiment default: high)",
    )
    technic = cmd.add_parser(
        "technic",
        help="Calibrate working Technic mechanisms on four independent briefs",
    )
    technic.add_argument("--name", required=True)
    technic.add_argument(
        "--refine-from",
        metavar="RUN",
        help="Start from a previous solver submission and its generators",
    )
    technic.add_argument(
        "--design-notes",
        metavar="FILE",
        help="Public text corrections for one refinement task",
    )
    technic.add_argument(
        "--task",
        action="append",
        choices=("compound", "differential", "worm", "charger"),
        help="Select cases for a separate follow-up",
    )
    technic.add_argument(
        "--checkpoint-first",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Keep a complete first build before investigating a subassembly",
    )
    technic.add_argument(
        "--image",
        help="Use this local solver image or a digest from a previous protocol",
    )
    technic.add_argument(
        "--report-only",
        action="store_true",
        help="Recheck saved submissions and regenerate the comparison offline",
    )
    technic.add_argument(
        "--guided", action=argparse.BooleanOptionalAction, default=None
    )
    technic.add_argument("--jobs", type=positive, default=2)
    cmd.add_parser("stats")
    args = p.parse_args(argv)
    if args.command == "technic":
        from .technic import run as technic_run

        asyncio.run(technic_run(args))
        return 0
    if args.command == "tune":
        from .tuning import tune

        result = asyncio.run(tune(args))
        print(json.dumps({k: v for k, v in result.items() if k != "tasks"}, indent=2))
        return 0
    m = select()
    if args.command == "stats":
        print(json.dumps(m["counts"]))
        return 0
    if args.command == "prepare":
        from .briefs import prepare

        prepare(args.pilot_only)
        if not args.pilot_only:
            from .release import export

            export()
    elif args.command == "run":
        from .runner import run

        asyncio.run(run(args.split, args.jobs, args.retry_infra))
    else:
        from .scoring import score, gallery

        keys = (
            m["pilot"]
            if args.split == "pilot"
            else [r["task"] for r in m["tasks"] if r["task"] not in m["pilot"]]
        )
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            list(pool.map(score, keys))
        print(json.dumps(gallery(keys, args.rates), indent=2))
    return 0
