"""Run one mapped workorder, archive its inputs, and verify its actual deliverables."""
import argparse
import json
from pathlib import Path
import shutil

from deliver import deliver, read
from ledger import run, save
from plan import compile_rules
from project import project


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("case", "table", "dictionary", "workorder", "mapping", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--draft", type=Path, help="case-specific conclusions to preserve")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        parser.error("Choose an empty output directory for this run")
    inputs = output / "recipe"
    inputs.mkdir()
    try:
        for name in ("case", "dictionary", "workorder", "mapping", "draft"):
            source = getattr(args, name)
            if source is not None:
                shutil.copyfile(source, inputs / (name + ".json"))
        rules, inspection = compile_rules(args.table, inputs / "dictionary.json", inputs / "workorder.json")
        save(inputs / "inspection.json", inspection)
        save(inputs / "rules.json", rules)
        if rules["unresolved"]:
            raise ValueError("Review recipe/inspection.json and rule questions: " + str(rules["unresolved"]))
        if rules.get("case_id") != read(inputs / "case.json").get("case_id"):
            raise ValueError("Workorder and original case ID differ")
        audit = output / "audit"
        audit.mkdir()
        run(args.table, rules, audit)
        mapping = read(inputs / "mapping.json")
        for filename, definition in mapping.get("projections", {}).items():
            target = (output / filename).resolve()
            if Path(filename).is_absolute() or not target.is_relative_to(output) or any(
                target.is_relative_to(d) for d in (audit, inputs)
            ) or target.suffix.lower() != ".csv":
                raise ValueError("Expected a new CSV under output: " + filename)
            target.parent.mkdir(parents=True, exist_ok=True)
            project(audit, definition, target, write=True)
        result = output / "result.json"
        report = deliver(inputs / "case.json", result, audit, mapping, build=True,
                         draft=inputs / "draft.json" if args.draft else None)
        save(inputs / "validation.json", report)
        print(json.dumps(report, ensure_ascii=False))
        return 2 if report["manual_review"] else 0
    except Exception as error:
        save(inputs / "failure.json", {"status": "failed", "reason": str(error)})
        raise


if __name__ == "__main__":
    raise SystemExit(main())
