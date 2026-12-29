"""Join per-method traces to the unchanged G.3 coverage inventory."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from classify_remaining import ROOT, covered, equivalents, methods, reason_of


def read_trace(directory):
    sources = sorted(directory.glob("*.json"))
    if not sources:
        raise ValueError("the trace directory contains no JSON files")
    traces = {}
    for source in sources:
        for method, evidence in json.loads(source.read_text(encoding="utf-8"))["methods"].items():
            if method in traces:
                raise ValueError(f"duplicate method in trace: {method}")
            traces[method] = evidence
    return traces


def skip_reason(reason):
    for prefix, label in (
        ("wine is not prepared", "Wine unavailable"),
        ("cannot bind", "Socket binding failed in the measurement environment"),
        ("ndisasm is not installed", "ndisasm unavailable"),
        ("setuptools and wheel are not installed", "setuptools and wheel unavailable"),
        ("yhp-sqlite is not installed", "SQLite helper unavailable"),
    ):
        if reason.lower().startswith(prefix.lower()):
            return label
    return "Trace records a skip. The reason needs individual review."


def measured(trace):
    if trace is None:
        return {"outcome": None, "evidence": "no-trace", "note": "No matching method trace."}
    runs = Counter()
    for name, count in trace["runs"].items():
        runs[name.split(":", 1)[0]] += count
    outcome = trace["outcome"]
    inprocess = trace["inprocess_reference"]
    if outcome == "skip":
        evidence = "skipped"
        note = skip_reason(trace.get("reason", ""))
    elif runs["built"] or runs["seed"]:
        evidence = "product-or-fixture-run"
        note = "A built executable or seed ran. Inspect assertions before declaring an equivalent."
    elif runs["python-cli"] or runs["rust-vm"] or inprocess:
        evidence = "reference-observed"
        note = "A reference ran in the method. Check its assertions and shared setup before concluding it is reference-only."
    else:
        evidence = "no-product-run-observed"
        note = "No direct product or reference execution was observed in the method. Shared setup and Python assertions need review."
    if outcome not in ("ok", "skip"):
        note = f"Trace outcome {outcome}. {note}"
    return {"outcome": outcome, "evidence": evidence, "runs": dict(sorted(runs.items())),
            "inprocess_reference": inprocess, "network": trace["network"], "note": note}


def audit(trace_dir, revision):
    traces = read_trace(trace_dir)
    recorded = covered()
    equivalent = equivalents()
    rows = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        for method, source, imports in methods(path):
            if method in recorded:
                continue
            status, program = equivalent.get(method, (None, None))
            if status == "equivalent":
                continue
            row = {"method": method, "classification": reason_of(source, imports, path.stem, method),
                   **measured(traces.get(method))}
            if status:
                row["equivalent"] = {"status": status, "program": program}
            rows.append(row)
    return {"schema": 1, "trace_commit": revision, "methods": rows}


def markdown(data):
    rows = data["methods"]
    lines = ["# G.3 per-method trace audit", "",
             "Trace commit " + data["trace_commit"] + ". The remaining list follows the current classifier.",
             "Runtime observations describe the historical run. They do not change coverage or establish equivalence.",
             "Setup outside individual methods is shared. A method can assert results produced during setup.",
             "Executable names and raw trace messages are omitted from this audit.", "",
             "| Evidence | Methods |", "|---|---:|"]
    for evidence, count in sorted(Counter(row["evidence"] for row in rows).items()):
        lines.append(f"| {evidence} | {count} |")
    lines += ["", "| Method | Source classification | Trace outcome | Observation |",
              "|---|---|---|---|"]
    for row in rows:
        counts = ", ".join(f"{kind} × {count}" for kind, count in row.get("runs", {}).items())
        context = [counts] if counts else []
        if row.get("inprocess_reference"):
            context.append("in-process reference")
        if row.get("network"):
            context.append("network")
        if row.get("equivalent"):
            context.append("partial equivalent")
        note = " ".join([row["note"], *context])
        classification = row["classification"].split(" (", 1)[0]
        lines.append(f"| {row['method']} | {classification} | {row['outcome'] or 'NOT MEASURED'} | {note} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--traces", type=Path, required=True)
    parser.add_argument("--trace-commit", required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--write", action="store_true")
    action.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{7,40}", args.trace_commit):
        parser.error("--trace-commit needs the source Git revision")
    data = audit(args.traces, args.trace_commit)
    outputs = {
        ROOT / "docs" / "TEST_REMAINING_AUDIT.md": markdown(data),
        ROOT / "tests" / "manifests" / "remaining_audit.json": json.dumps(data, indent=2, ensure_ascii=False) + "\n",
    }
    for path, content in outputs.items():
        if args.write:
            path.write_text(content, encoding="utf-8")
        elif not path.exists() or path.read_text(encoding="utf-8") != content:
            parser.exit(1, f"stale: {path.name}\n")
    print(f"{len(data['methods'])} remaining methods audited against {args.trace_commit}.")


if __name__ == "__main__":
    main()
