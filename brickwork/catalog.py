"""Build an offline Rebrickable catalog and select versioned set inventories."""

from __future__ import annotations

import csv
import gzip
import os
import re
import shutil
import sqlite3
import tempfile
import urllib.request
from collections import Counter
from contextlib import closing
from functools import cache
from pathlib import Path

from bricklayer import Color, Element, Rotation
from bricklayer.ldraw.meshes import default_store
from bricklayer.ldraw.partdata import part_ids

DATA = Path(__file__).resolve().parents[1] / "data"
DB = DATA / "catalog.sqlite"
BASE = "https://cdn.rebrickable.com/media/downloads/"
# Only import fields used for lookup or inventory arithmetic.
SCHEMA = {
    "parts": "part_num TEXT PRIMARY KEY, name TEXT, part_cat_id INTEGER",
    "part_categories": "id INTEGER PRIMARY KEY, name TEXT",
    "sets": "set_num TEXT PRIMARY KEY, name TEXT, year INTEGER, num_parts INTEGER",
    "colors": "id INTEGER PRIMARY KEY, name TEXT, rgb TEXT",
    "inventories": "id INTEGER PRIMARY KEY, version INTEGER, set_num TEXT",
    "inventory_parts": "inventory_id INTEGER, part_num TEXT, color_id INTEGER, quantity INTEGER, is_spare INTEGER",
    "inventory_sets": "inventory_id INTEGER, set_num TEXT, quantity INTEGER",
    "inventory_minifigs": "inventory_id INTEGER, fig_num TEXT, quantity INTEGER",
}


def norm(value):
    return re.sub(r"[^a-z0-9]", "", value.lower())


def download(name, directory):
    with (
        urllib.request.urlopen(BASE + name, timeout=120) as src,
        (directory / name).open("wb") as dst,
    ):
        shutil.copyfileobj(src, dst)


def csv_rows(path, fields):
    with gzip.open(path, "rt", encoding="utf-8", newline="") as src:
        reader = csv.DictReader(src)
        if not set(fields) <= set(reader.fieldnames or []):
            raise ValueError(f"unexpected header in {path.name}")
        for row in reader:
            if "is_spare" in fields:
                row["is_spare"] = {"True": 1, "False": 0}[row["is_spare"]]
            yield tuple(row[k] for k in fields)


def sync(refresh=False):
    DATA.mkdir(exist_ok=True)
    cache_dir = DATA / "rebrickable"
    cache_dir.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DATA) as folder:
        tmp = Path(folder)
        with closing(sqlite3.connect(tmp / DB.name)) as db, db:
            for table, schema in SCHEMA.items():
                name = table + ".csv.gz"
                source = cache_dir / name
                if refresh or not source.exists():
                    download(name, tmp)
                    source = tmp / name
                fields = [s.split()[0] for s in schema.split(", ")]
                db.execute(f"CREATE TABLE {table} ({schema})")
                placeholders = ",".join("?" for _ in fields)
                db.executemany(
                    f"INSERT INTO {table} VALUES ({placeholders})",
                    csv_rows(source, fields),
                )

            db.executescript("""
                CREATE UNIQUE INDEX inventory_version ON inventories(set_num,version);
                CREATE INDEX stock_by_inventory ON inventory_parts(inventory_id);
                CREATE INDEX stock_by_part ON inventory_parts(part_num,color_id);
                CREATE INDEX child_sets ON inventory_sets(inventory_id);
                CREATE INDEX figures ON inventory_minifigs(inventory_id);
                ALTER TABLE parts ADD COLUMN ldraw_id TEXT;
                ALTER TABLE colors ADD COLUMN sdk_color TEXT;
            """)
            shapes = set(part_ids()) & set(default_store().part_ids())
            db.executemany(
                "UPDATE parts SET ldraw_id=? WHERE part_num=?", ((p, p) for p in shapes)
            )
            # Official 62821.dat identifies Rebrickable 62821b in its LDraw keywords.
            if "62821" in shapes:
                db.execute("UPDATE parts SET ldraw_id='62821' WHERE part_num='62821b'")
            names = {norm(c.name): c.name for c in Color}
            db.executemany(
                "UPDATE colors SET sdk_color=? WHERE id=?",
                [
                    (names.get(norm(name)), code)
                    for code, name in db.execute("SELECT id,name FROM colors")
                ],
            )
            with (tmp / "parts.csv").open("w", newline="", encoding="utf-8") as dst:
                writer = csv.writer(dst)
                writer.writerow(("part_num", "name", "category", "ldraw_id"))
                writer.writerows(
                    db.execute("""
                    SELECT p.part_num,p.name,c.name,p.ldraw_id FROM parts p
                    LEFT JOIN part_categories c ON c.id=p.part_cat_id ORDER BY p.part_num
                """)
                )
        for path in tmp.glob("*.gz"):
            os.replace(path, cache_dir / path.name)
        os.replace(tmp / "parts.csv", DATA / "parts.csv")
        os.replace(tmp / DB.name, DB)


def connect():
    if not DB.is_file():
        raise ValueError("Run ./lego sync to download and index the catalog")
    db = sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def search_sets(db, query, limit):
    return db.execute(
        """
        SELECT s.set_num,s.name,s.year,s.num_parts,
               (SELECT group_concat(version) FROM inventories WHERE set_num=s.set_num) versions
        FROM sets s WHERE s.set_num LIKE ? OR s.name LIKE ?
        ORDER BY s.set_num=? DESC,s.set_num=? DESC,s.year DESC,s.set_num LIMIT ?
    """,
        (query + "%", "%" + query + "%", query, query + "-1", limit),
    )


def search_parts(db, query, limit):
    return db.execute(
        """
        SELECT p.part_num,p.name,c.name category,p.ldraw_id FROM parts p
        LEFT JOIN part_categories c ON c.id=p.part_cat_id
        WHERE p.part_num=? OR p.ldraw_id=? OR p.name LIKE ? OR c.name=?
        ORDER BY p.part_num=? DESC,(p.ldraw_id IS NOT NULL) DESC,length(p.name),p.part_num LIMIT ?
    """,
        (query, query, "%" + query + "%", query, query, limit),
    )


def inspect_part(db, number, connectors=False):
    row = db.execute(
        "SELECT part_num,name,ldraw_id FROM parts WHERE part_num=? OR ldraw_id=? ORDER BY part_num=? DESC,part_num LIMIT 1",
        (number, number, number),
    ).fetchone()
    if not row:
        raise ValueError(f"Unknown Rebrickable part {number!r}")
    if not row["ldraw_id"]:
        raise ValueError(
            f"{number}: {row['name']} has no verified geometry in this catalog"
        )
    element = Element(row["ldraw_id"], Color.WHITE)
    low, high = element.bounding_box

    def coordinates(v):
        return [round(axis, 6) for axis in v]

    result = dict(
        part_num=row["part_num"],
        name=row["name"],
        units=["studs", "studs", "bricks"],
        alignment_xyz=[
            element.alignment_width,
            element.alignment_depth,
            element.alignment_height,
        ],
        bounds_xyz=[coordinates(low), coordinates(high)],
        connector_counts=dict(
            sorted(Counter(c.type.name for c in element.connectors).items())
        ),
    )
    if connectors:
        result["connectors"] = [
            dict(
                type=c.type.name,
                xyz=coordinates(c.position),
                axis=coordinates(c.axis),
                side=coordinates(c.side),
            )
            for c in sorted(
                element.connectors,
                key=lambda c: (
                    c.type.name,
                    tuple(c.position),
                    tuple(c.axis),
                    tuple(c.side),
                ),
            )
        ]
    return result


def set_spec(db, spec):
    # A set suffix (-1 etc.) and its inventory version (@2 etc.) are independent.
    match = re.fullmatch(r"([^@*]+)(?:@([1-9]\d*))?(?:\*([1-9]\d*))?", spec)
    if not match:
        raise ValueError(f"Invalid selection {spec!r}, expected SET[@VERSION][*COPIES]")
    number, version, copies = match.groups()
    if not db.execute("SELECT 1 FROM sets WHERE set_num=?", (number,)).fetchone():
        if db.execute(
            "SELECT 1 FROM sets WHERE set_num=?", (number + "-1",)
        ).fetchone():
            number += "-1"
        else:
            raise ValueError(f"Unknown set {number!r}")
    if version is None:
        version = db.execute(
            "SELECT min(version) FROM inventories WHERE set_num=?", (number,)
        ).fetchone()[0]
        if version is None:
            raise ValueError(f"No inventory for {number}")
    return number, int(version), int(copies or 1)


class Stock:
    """A read-only pool of (Rebrickable part_num, color_id) quantities for one design."""

    def __init__(self, db, specs, spares=False):
        self.db = db
        self.spares = spares
        self.selected = Counter()
        for spec in specs:
            number, version, qty = set_spec(db, spec)
            self.selected[number, version] += qty
        if not self.selected:
            raise ValueError("Select at least one set")
        self.quantities = Counter()
        self.by_set = {}

        @cache
        def expand(number, version, ancestors=()):
            if number in ancestors:
                raise ValueError(f"Cycle in catalog inventory for {number}")
            inv = db.execute(
                "SELECT id FROM inventories WHERE set_num=? AND version=?",
                (number, version),
            ).fetchone()
            if not inv:
                raise ValueError(f"No inventory for {number} version {version}")
            counts = Counter()
            for part, color, qty in db.execute(
                """
                SELECT part_num,color_id,SUM(quantity) FROM inventory_parts
                WHERE inventory_id=? AND (is_spare=0 OR ?) GROUP BY part_num,color_id
            """,
                (inv[0], spares),
            ):
                counts[part, color] = qty
            for child, qty in db.execute(
                """
                SELECT set_num,quantity FROM inventory_sets WHERE inventory_id=?
                UNION ALL SELECT fig_num,quantity FROM inventory_minifigs WHERE inventory_id=?
            """,
                (inv[0], inv[0]),
            ):
                for k, v in expand(child, 1, ancestors + (number,)).items():
                    counts[k] += v * qty
            return counts

        for (number, version), qty in self.selected.items():
            counts = Counter({k: v * qty for k, v in expand(number, version).items()})
            self.by_set[number, version] = counts
            self.quantities.update(counts)
        self.parts = {}
        for part in sorted({k[0] for k in self.quantities}):
            row = db.execute(
                "SELECT name,ldraw_id FROM parts WHERE part_num=?", (part,)
            ).fetchone()
            self.parts[part] = tuple(row) if row else ("Unknown", None)
        self.colors = {
            r[0]: tuple(r[1:])
            for r in db.execute("SELECT id,name,sdk_color FROM colors")
        }

    def rows(self):
        for (p, c), qty in sorted(self.quantities.items()):
            name, geometry = self.parts[p]
            color, sdk = self.colors[c]
            yield dict(
                part_num=p,
                name=name,
                color_id=c,
                color=color,
                quantity=qty,
                ldraw_id=geometry,
                sdk_color=sdk,
            )

    def element(self, part_num, color_id):
        """Construct an element from this palette. Export audits every placed copy."""
        part_num = str(part_num)
        if not self.quantities[part_num, color_id]:
            alternatives = ", ".join(
                f"{color} ({qty} pcs)"
                for (number, color), qty in sorted(self.quantities.items())
                if number == part_num
            )
            raise ValueError(
                f"Selected sets have zero of {part_num} in Rebrickable color {color_id}"
                + (
                    f". Stocked color IDs: {alternatives}"
                    if alternatives
                    else f". Find a donor with ./lego sources {part_num} --color {color_id}"
                )
            )
        _, part = self.parts[part_num]
        _, color = self.colors[color_id]
        if not part or not color:
            raise ValueError(
                f"No verified SDK part/color mapping for {part_num}/{color_id}"
            )
        return Element(part, Color[color])

    def place(self, model, part_num, color_id, x, y, z_plates, turn=0):
        """Add on the stud grid. Height is in plates, turn in quarter-turns."""
        return model.add(
            self.element(part_num, color_id), (x, y, z_plates / 3), Rotation(turn)
        )


def source_sets(db, part, color, limit):
    """Which standard inventories contain the part, including bundled sets and figures."""
    return db.execute(
        """
        WITH RECURSIVE edges(parent,child,qty) AS (
          SELECT inventory_id,set_num,quantity FROM inventory_sets UNION ALL
          SELECT inventory_id,fig_num,quantity FROM inventory_minifigs
        ), stock(number,qty,path) AS (
          SELECT i.set_num,SUM(ip.quantity),'|' || i.set_num || '|'
          FROM inventory_parts ip JOIN inventories i ON i.id=ip.inventory_id
          WHERE ip.part_num=? AND (? IS NULL OR ip.color_id=?) AND ip.is_spare=0 AND i.version=(SELECT min(v.version) FROM inventories v WHERE v.set_num=i.set_num)
          GROUP BY i.set_num
          UNION ALL
          SELECT i.set_num,s.qty*e.qty,s.path || i.set_num || '|'
          FROM stock s JOIN edges e ON e.child=s.number JOIN inventories i ON i.id=e.parent
          WHERE i.version=(SELECT min(v.version) FROM inventories v WHERE v.set_num=i.set_num) AND instr(s.path,'|' || i.set_num || '|')=0
        )
        SELECT s.set_num,s.name,s.year,SUM(k.qty) quantity FROM stock k JOIN sets s ON s.set_num=k.number
        GROUP BY s.set_num ORDER BY quantity DESC,s.year DESC,s.set_num LIMIT ?
    """,
        (part, color, color, limit),
    )


def palette(db, queries, limit, connectors=False):
    """Find mesh-backed parts and stocked LDraw colours in a single process."""
    from bricklayer.ldraw.conversion import LDrawVec, LDRAW_TO_STUD
    from bricklayer.ldraw.partdata import record

    rows = {}
    result = {}
    for query in queries:
        words = query.split()
        filters = " AND ".join("p.name LIKE ?" for _ in words) or "0"
        found = db.execute(
            f"""SELECT p.part_num,p.ldraw_id,p.name FROM parts p
                WHERE p.ldraw_id IS NOT NULL AND (p.part_num=? OR p.ldraw_id=? OR ({filters}))
                ORDER BY p.part_num=? DESC, length(p.name),p.part_num LIMIT ?""",
            (query, query, *(f"%{word}%" for word in words), query, limit),
        )
        result[query] = []
        for number, ldraw_id, name in found:
            if number not in rows:
                geometry = record(ldraw_id)
                bounds = geometry.ldraw_bounds
                colors = db.execute(
                    """SELECT DISTINCT c.sdk_color FROM inventory_parts i
                       JOIN colors c ON c.id=i.color_id
                       WHERE i.part_num=? AND c.sdk_color IS NOT NULL""",
                    (number,),
                )
                rows[number] = dict(
                    id=ldraw_id,
                    name=name,
                    bounds_ldu=[list(v) for v in bounds] if bounds else None,
                    colors=sorted({Color[c[0]].ldraw_id for c in colors}),
                )
                if number != ldraw_id:
                    rows[number]["part_num"] = number
                if connectors:
                    local = geometry.ldraw_to_element_pose.inverse
                    rows[number]["connectors_ldu"] = [
                        dict(
                            type=raw.type.name,
                            xyz=LDrawVec.from_position(raw.position)
                            .array.round(4)
                            .tolist(),
                            axis=(LDRAW_TO_STUD.transpose @ raw.axis)
                            .array.round(4)
                            .tolist(),
                            side=(LDRAW_TO_STUD.transpose @ raw.side)
                            .array.round(4)
                            .tolist(),
                        )
                        for conn in geometry.connectors
                        for raw in [conn.transformed(local)]
                    ]
            result[query].append(rows[number])
    return result
