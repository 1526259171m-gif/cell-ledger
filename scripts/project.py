"""Write or check case-specific CSV columns against a verified cell ledger."""
import argparse
import csv
import json
from pathlib import Path

from verify import verify


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def csv_value(value):
    if value is None:
        return ""
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def expected_table(audit, spec):
    """record keeps each input row; retained emits one row per retained cell."""
    require(set(spec) == {"grain", "columns"}, "Specify grain and ordered columns")
    grain = spec["grain"]
    require(grain in ("record", "retained"), "Unknown table grain")
    columns = spec["columns"]
    require(isinstance(columns, dict) and columns and all(columns), "Empty output columns")
    source = load(audit / "raw.json")
    quality = load(audit / "quality.json")
    rules = load(audit / "rules.json")
    layouts = [rules["long"]] if rules.get("long") else rules["wide"]
    measurements = {layout["value"] for layout in layouts}
    cells = [json.loads(line) for line in
             (audit / "ledger.jsonl").read_text(encoding="utf8").splitlines()]
    by_row = {}
    for cell in cells:
        by_row.setdefault(cell["row"], {})[cell["field"]] = cell

    for name, selector in columns.items():
        require(isinstance(selector, dict), f"{name}: expected a column definition")
        if set(selector) == {"source"}:
            require(selector["source"] in quality["input_fields"], f"{name}: unknown source column")
        elif set(selector) == {"key"}:
            require(selector["key"] in rules["key"], f"{name}: unknown identity column")
        else:
            allowed = {"cell", "field"} if grain == "record" else {"cell"}
            require(set(selector) == allowed, f"{name}: incompatible column selector")
            require(selector["cell"] in cells[0], f"{name}: unknown ledger attribute")
            if grain == "record":
                require(selector["field"] in measurements, f"{name}: unknown measurement column")

    if grain == "record":
        contexts = ((i, next(iter(by_row[i].values()))) for i in range(1, len(source) + 1))
    else:
        contexts = ((c["row"], c) for c in cells if c["disposition"] == "retain")
    rows = []
    for i, current in contexts:
        values = []
        for selector in columns.values():
            if "source" in selector:
                value = source[i - 1].get(selector["source"])
            elif "key" in selector:
                value = current["key"][selector["key"]]
            else:
                selected = by_row[i][selector["field"]] if grain == "record" else current
                value = selected[selector["cell"]]
            values.append(csv_value(value))
        rows.append(values)
    return list(columns), rows


def project(audit, spec, target, write=False):
    header, rows = expected_table(audit, spec)
    if write:
        with target.open("x", encoding="utf8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(header)
            writer.writerows(rows)
    with target.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        require(next(reader, None) == header, f"{target.name}: column names or order differ")
        for i, expected in enumerate(rows, 1):
            actual = next(reader, None)
            require(actual is not None, f"{target.name}: missing record {i}")
            require(len(actual) == len(header), f"{target.name}: wrong width at record {i}")
            for col, left, right in zip(header, expected, actual):
                require(left == right, f"{target.name}: record {i}, column {col} differs")
        require(next(reader, None) is None, f"{target.name}: extra records")
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit", type=Path)
    parser.add_argument("mapping", type=Path, help="delivery map containing projections")
    parser.add_argument("root", type=Path, help="output root used for relative CSV paths")
    parser.add_argument("--write", action="store_true", help="create new files, then check")
    args = parser.parse_args()
    verify(args.audit)
    tables = load(args.mapping)["projections"]
    require(isinstance(tables, dict) and tables, "No projections declared")
    for filename, definition in tables.items():
        target = (args.root / filename).resolve()
        require(not Path(filename).is_absolute() and target.is_relative_to(args.root.resolve())
                and not target.is_relative_to(args.audit.resolve()), "Choose a path inside output, outside audit")
        if args.write:
            target.parent.mkdir(parents=True, exist_ok=True)
        count = project(args.audit, definition, target, args.write)
        print(f"Verified {count} {definition['grain']} rows in {filename}")
