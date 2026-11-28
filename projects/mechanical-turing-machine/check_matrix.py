"""Run every possible stopping distance in each of the four supplied assemblies."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from verify import verify


CONFIGS = {
    "erase-R": "model.ldr",
    "erase-L": "variants/erase-L.ldr",
    "mark-R": "variants/mark-R.ldr",
    "mark-L": "variants/mark-L.ldr",
}


def check_case(job):
    path, name, prefix, selected_example, frame_step = job
    program, direction = name.split("-")
    stop = int(program == "mark")
    bit, halt = str(1 - stop), str(stop)
    if prefix == 0:
        word = halt * 8
    elif prefix == 8:
        word = bit * 8
    else:
        suffix = (halt + bit) * 4
        word = bit * prefix + suffix[: 8 - prefix]
    if direction == "L":
        word = word[::-1]
    # Exercise the published pose for its three-write demonstration.
    result = verify(path, None if selected_example else word, 0.5, frame_step)
    run = result["execution"]
    expected = "END_OF_TAPE" if prefix == 8 else "HALT"
    outputs = sum(1 for row in run["trace"] if row["move"] != 0)
    if (
        result["direction"] != direction
        or result["contact"]["stop_symbol"] != stop
        or outputs != prefix
        or run["status"] != expected
        or not result["sampled_geometry_pass"]
    ):
        raise ValueError(
            f"{name}, prefix {prefix}: verify the head and the drive: {result['assembly_sweep']}"
        )
    return name, selected_example, result


def broken_controls(path, frame_step):
    """Run deliberate physical failures; recognize an expected failure reason only."""
    source = path.read_text().splitlines()
    controls = {}
    with TemporaryDirectory() as directory:
        for name, marker, axis, reason in [
            ("reader raised", "HEAD", 3, "Reader should block exactly one symbol"),
            ("writer raised", "WRITE", 3, "Writer transferred"),
            ("end stop raised", "ENDSTOP", 3, "does not meet the fixed end stop"),
        ]:
            lines = source.copy()
            i = lines.index(f"0 !TM {marker}") + 1
            fields = lines[i].split()
            fields[axis] = str(float(fields[axis]) - 80)
            lines[i] = " ".join(fields)
            broken = Path(directory) / "broken.ldr"
            broken.write_text("\n".join(lines))
            try:
                verify(broken, None, 0.5, frame_step)
            except ValueError as exc:
                if reason not in str(exc):
                    raise
                controls[name] = str(exc)
            else:
                raise ValueError(f"Missed deliberately broken control: {name}")
    return controls


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument(
        "--out", type=Path, help="Write verification reports into this directory"
    )
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--frame-step", type=float, default=1.0)
    args = parser.parse_args()
    if not 1 <= args.jobs <= 8 or not 0.05 <= args.frame_step <= 10:
        parser.error("Use --jobs in 1..8 and --frame-step in 0.05..10 LDU")
    target = args.out or args.project / "verification"
    jobs = [
        (args.project / relative, name, prefix, prefix == 3, args.frame_step)
        for name, relative in CONFIGS.items()
        for prefix in range(9)
    ]
    summary = {
        "physical_trajectories": len(jobs),
        "software_program_input_pairs": 0,
        "frame_step_ldu": args.frame_step,
        "configurations": {},
    }
    examples = {}
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        for name, example, result in pool.map(check_case, jobs):
            config = summary["configurations"].setdefault(
                name,
                {
                    "model_sha256": result["model_sha256"],
                    "contact": result["contact"],
                    "software_inputs_checked": result["software_inputs_checked"],
                    "cases": [],
                },
            )
            counts = result["assembly_sweep"]
            run = result["execution"]
            config["cases"].append(
                dict(
                    input=result["initial_tape"],
                    output=run["final_tape"],
                    status=run["status"],
                    stopped_cell=run["head"],
                    written=sum(row["move"] != 0 for row in run["trace"]),
                    **counts,
                )
            )
            if example:
                examples[name] = result
    summary["software_program_input_pairs"] = sum(
        c["software_inputs_checked"] for c in summary["configurations"].values()
    )
    summary["broken_hardware_controls_detected"] = broken_controls(
        args.project / CONFIGS["erase-R"], args.frame_step
    )
    target.mkdir(exist_ok=True, parents=True)
    for name, report in {**examples, "matrix": summary}.items():
        path = target / (name + ".json")
        path.write_text(json.dumps(report, indent=2) + "\n")
    print(
        f"{len(jobs)} physical trajectories, {summary['software_program_input_pairs']} program/input pairs, "
        f"{len(summary['broken_hardware_controls_detected'])} induced faults detected"
    )


if __name__ == "__main__":
    main()
