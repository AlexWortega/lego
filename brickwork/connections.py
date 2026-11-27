"""Measured connector mates and a separate, typed Technic torque path."""

from collections import defaultdict, deque
from pathlib import Path

from bricklayer.geometry.connections import connectors_mate

from .catalog import connect
from .inspection import read_model
from .mechanism import AXLES, analyze_mechanism

# Inline rigid axle joiners. A freely rotating round pin hole never transmits torque.
COUPLERS = {"59443", "6538b", "6538c", "26287"}


def keyed_path(graph, sources, targets, intermediates):
    targets = set(targets)
    parents = {n: None for n in sources}
    pending = deque(sorted(parents))
    while pending:
        current = pending.popleft()
        if current in targets:
            path = []
            while current is not None:
                path.append(current)
                current = parents[current]
            return path[::-1]
        for neighbor in sorted(graph[current]):
            if neighbor not in parents and (
                neighbor in intermediates or neighbor in targets
            ):
                parents[neighbor] = current
                pending.append(neighbor)
    return []


def connection_report(path):
    model, warnings = read_model(Path(path).read_text(encoding="utf-8-sig"))
    mechanism = analyze_mechanism(model, warnings)
    return analyze_connections(model, mechanism)


def moving_contacts(mechanism):
    """Geometry-derived moving interfaces, kept outside the structural component graph."""
    links = []

    def add(a, b, kind):
        links.append({"parts": [a, b], "type": kind})

    for a, b in mechanism["spur_meshes"]:
        add(a, b, "spur_mesh")
    for pair in mechanism["worm_pairs"]:
        add(pair["worm"], pair["wheel"], "worm_mesh")
    for d in mechanism["differentials"]:
        for p in d["input_pinions"]:
            add(p, d["carrier"], "ring_mesh")
        for spider in d["spider"]:
            add(d["carrier"], spider, "spider_mount")
            for gear in d["side_gears"]:
                add(spider, gear, "bevel_mesh")
    for slider in mechanism["engine"]["crank_linked_sliders"]:
        add(slider["rod"], slider["piston"], "piston_joint")
        add(slider["piston"], slider["cylinder"], "slider_guide")
    return links


def analyze_connections(model, mechanism):
    leaves = model.flattened_placements
    numbers = {i: p.content.ldraw_id for i, p in enumerate(leaves, 1)}
    keyed = defaultdict(set)
    pairs = []
    joined = set()
    rims = defaultdict(set)
    with connect() as db:
        tyre_ids = {
            n
            for (n,) in db.execute(
                "select distinct ldraw_id from parts where name like 'Tyre %' or name like 'Tire %'"
            )
        }
    for a, b in model._mating.pairs:
        ai, bi = a + 1, b + 1
        kinds = sorted(
            {
                (x.type.name, y.type.name)
                for x in leaves[a].connectors
                for y in leaves[b].connectors
                if connectors_mate(x, y)
            }
        )
        pairs.append(dict(parts=[ai, bi], types=kinds))
        joined.update((ai, bi))
        for left, right in kinds:
            if {left, right} == {"axle", "axle_hole"}:
                keyed[ai].add(bi)
                keyed[bi].add(ai)
            if left.startswith("fixed_") and right.startswith("fixed_"):
                if numbers[ai] in tyre_ids:
                    rims[bi].add(ai)
                if numbers[bi] in tyre_ids:
                    rims[ai].add(bi)
    intermediates = {i for i, n in numbers.items() if n in AXLES or n in COUPLERS}
    crank = mechanism["engine"]["linked_webs"]
    differentials = []
    for d in mechanism["differentials"]:
        drive = keyed_path(keyed, crank, d["input_pinions"], intermediates)
        outputs = []
        for gear in d["side_gears"]:
            path_to_rim = keyed_path(keyed, [gear], rims, intermediates)
            outputs.append(
                dict(
                    side_gear=gear,
                    keyed_path=path_to_rim,
                    tyres=sorted(rims[path_to_rim[-1]]) if path_to_rim else [],
                )
            )
        complete = (
            bool(drive)
            and d["ring_seated"]
            and d["independent_outputs"]
            and bool(d["spider"])
            and len(outputs) == 2
            and all(o["tyres"] for o in outputs)
            and outputs[0]["keyed_path"][-1] != outputs[1]["keyed_path"][-1]
        )
        differentials.append(
            dict(
                carrier=d["carrier"],
                spiders=d["spider"],
                crank_to_pinion=drive,
                side_outputs=outputs,
                input_pinions=d["input_pinions"],
                ring_seated=d["ring_seated"],
                independent_outputs=d["independent_outputs"],
                crank_to_both_tyres=bool(complete),
            )
        )
    groups = defaultdict(list)
    for i, root in enumerate(model._component_roots, 1):
        groups[root].append(i)
    return dict(
        part_count=len(leaves),
        part_numbers=numbers,
        connector_pair_count=len(pairs),
        component_count=len(groups),
        isolated=sorted(set(numbers) - joined),
        components=sorted(groups.values(), key=lambda c: (-len(c), c[0])),
        connector_pairs=pairs,
        moving_contacts=moving_contacts(mechanism),
        crank_webs=crank,
        verified_sliders=len(mechanism["engine"]["crank_linked_sliders"]),
        differentials=differentials,
        warnings=mechanism["warnings"],
    )


def summary(report, part=None):
    out = {
        key: report[key]
        for key in (
            "part_count",
            "connector_pair_count",
            "component_count",
            "verified_sliders",
            "differentials",
            "warnings",
        )
    }
    out["isolated_count"] = len(report["isolated"])
    if part is not None:
        if part not in report["part_numbers"]:
            raise ValueError(
                f"Unknown placement {part}; use 1 to {report['part_count']}"
            )
        out["part"] = [part, report["part_numbers"][part]]
        out["mates"] = [e for e in report["connector_pairs"] if part in e["parts"]]
        out["moving_contacts"] = [
            e for e in report["moving_contacts"] if part in e["parts"]
        ]
    return out
