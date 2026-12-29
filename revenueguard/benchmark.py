"""Score RevenueGuard using a folder of evidence and separate per-order decisions.

The bundled labels are synthetic development examples. The default run is
offline. Model comparisons require a named local profile and never use a remote.
"""
import argparse
from base64 import b64encode
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from time import perf_counter

from .intake import MAX_BATCH, MAX_FILE
from .investigation import investigate


DEFAULT = Path(__file__).with_name("benchmark_data")
STATUSES = ("Proposed", "Billed", "Excluded", "Review")
METHODS = ("rules", "analyst", "llm", "rag")


def outcomes(rows):
    """Require distinct source IDs. Fuzzy matching here could hide a wrong order."""
    result = {}
    for row in rows:
        order, status, amount = row["order"], row["status"], row["amount"]
        if (not isinstance(order, str) or not order.strip() or len(order) > 180
                or not order.isprintable() or order in result):
            raise ValueError("Each outcome needs a distinct, nonempty work order.")
        if (status not in STATUSES or type(amount) is not int or not 0 <= amount < 10**12
                or (status == "Proposed") != (amount > 0)):
            raise ValueError(f"{order} needs positive cents for Proposed and zero for Billed, Excluded or Review.")
        result[order] = (status, amount)
    return result


def _read(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        if next(reader, []) != ["order", "status", "amount_cents"]:
            raise ValueError(f"{path.name} needs the header order,status,amount_cents.")
        rows = []
        for row in reader:
            if len(row) != 3 or not re.fullmatch(r"[0-9]{1,12}", row[2]):
                raise ValueError(f"{path.name} line {reader.line_num} needs three fields and integer cents.")
            rows.append(dict(order=row[0].strip(), status=row[1].strip(), amount=int(row[2])))
        return outcomes(rows)


def score(gold, predicted):
    """Proposal detection counts orders. Dollar errors never cancel across orders."""
    if not gold:
        raise ValueError("Provide at least one labeled outcome.")
    orders = sorted(gold.keys() | predicted.keys())
    tp = expected_count = found_count = missed = excess = status_hits = amount_hits = 0
    differences = []
    for order in orders:
        correct, target = gold.get(order, (None, 0))
        actual, value = predicted.get(order, (None, 0))
        expected_count += target > 0
        found_count += value > 0
        tp += target > 0 and value > 0
        missed += max(0, target - value)
        excess += max(0, value - target)
        status_hits += correct == actual
        amount_hits += order in predicted and order in gold and target == value
        if (correct, target) != (actual, value):
            differences.append(dict(order=order, expected=correct, actual=actual,
                                    expected_cents=target if correct else None,
                                    actual_cents=value if actual else None))
    size = len(orders)
    return dict(orders=size, expected_proposals=expected_count, proposed=found_count,
                true_positives=tp, false_positives=found_count - tp, false_negatives=expected_count - tp,
                precision=tp / found_count if found_count else None,
                recall=tp / expected_count if expected_count else None,
                missed_cents=missed, excess_cents=excess, status_accuracy=status_hits / size,
                amount_accuracy=amount_hits / size, exact_accuracy=(size - len(differences)) / size,
                differences=differences)


def _inputs(folder, predictions):
    labels = folder / "gold.csv"
    gold = _read(labels)
    if not gold:
        raise ValueError("gold.csv needs at least one labeled order.")
    external, excluded = {}, [labels]
    for item in predictions:
        name, _, filename = item.partition("=")
        path = Path(filename)
        if (not filename or not re.fullmatch(r"[\w.-]{1,64}", name) or name.casefold() in METHODS
                or name in external or path.samefile(labels)):
            raise ValueError("Give each external prediction a unique NAME=FILE.csv separate from gold.csv.")
        excluded.append(path)
        external[name] = _read(path)
    files = []
    size = 0
    for path in sorted(folder.iterdir()):
        if not path.is_file() or any(path.samefile(ex) for ex in excluded):
            continue
        if path.is_symlink() or path.name.casefold() == "gold.csv":
            raise ValueError("Use ordinary evidence files and a single gold.csv.")
        length = path.stat().st_size
        size += length
        if size > MAX_BATCH or length > MAX_FILE or len(files) >= 16:
            raise ValueError("Use up to 16 evidence files of 4 MiB each, 8 MiB total.")
        files.append(dict(name=path.name, content=b64encode(path.read_bytes()).decode("ascii")))
    if not files:
        raise ValueError("Include evidence files alongside gold.csv.")
    return files, gold, external


def _local(method, model):
    from calder import operations, providers
    if not any(p["id"] == model and p["local"] for p in providers.catalog()):
        raise ValueError("Choose a configured local profile ID. Remote models are disabled for benchmarks.")
    owner = "revenueguard-benchmark"
    operations.guard(owner, dict(action="benchmark", project="revenueguard"))
    if method == "analyst":
        from .analyst import Analyst
        return Analyst(owner, model)
    from .baselines import Baseline
    return Baseline(owner, model)


def _run(method, model, files, gold):
    start, engine = perf_counter(), None
    result = dict(method=method, usage=dict(calls=0, errors=0, total=0, cost_usd=0))
    try:
        if method != "rules":
            engine = _local(method, model)
        if method in ("llm", "rag"):
            rows = engine.predict(files, method)
            if engine.invalid:
                result["invalid"] = engine.invalid
        else:
            rows = investigate(files, engine)["rows"]
        if engine and not engine.usage["calls"]:
            raise ValueError("The selected model recorded no calls.")
        result["metrics"] = score(gold, outcomes(rows))
    except (ValueError, ConnectionError, TimeoutError) as exc:
        result["error"] = str(exc)
    if engine:
        result["usage"] = engine.usage
    result["duration_ms"] = round((perf_counter() - start) * 1000, 3)
    return result


def evaluate(folder=DEFAULT, predictions=(), model=None, baselines=False):
    if baselines and not model:
        raise ValueError("--baselines requires --model with a configured local profile ID.")
    if model is not None and not model.strip():
        raise ValueError("Select a nonempty local model profile ID.")
    files, gold, external = _inputs(folder, predictions)
    results = []
    text_files = any(Path(f["name"]).suffix.lower() in (".pdf", ".txt", ".md", ".docx") for f in files)
    if text_files:
        results.append(dict(method="rules", skipped="Text evidence requires --model. No evidence was dropped."))
    else:
        results.append(_run("rules", None, files, gold))
    if model:
        results.append(_run("analyst", model, files, gold))
        if baselines:
            results.extend(_run(method, model, files, gold) for method in ("llm", "rag"))
    results.extend(dict(method=name, metrics=score(gold, rows), usage=None, duration_ms=None)
                   for name, rows in external.items())
    return dict(dataset=folder.name, development=folder.resolve() == DEFAULT.resolve(), profile=model,
                evidence_sha256=sha256(json.dumps(files, sort_keys=True).encode()).hexdigest(),
                evidence=[f["name"] for f in files], labels=len(gold),
                expected_cents=sum(amount for _, amount in gold.values()), results=results)


def _display(report):
    def percent(value):
        return "n/a" if value is None else f"{value:.2%}"

    print("Synthetic development examples" if report["development"] else "User-supplied labels")
    print(f"{report['labels']} orders | USD {report['expected_cents'] / 100:,.2f} expected | "
          f"{len(report['evidence'])} evidence files")
    if report["profile"]:
        print(f"Local profile {report['profile']}")
    for entry in report["results"]:
        usage = entry.get("usage")
        print(f"\n{entry['method']}")
        if usage is None:
            print("  Timing, calls and cost unknown.")
        else:
            cost = usage["cost_usd"]
            print(f"  {entry['duration_ms']:.2f} ms | {usage['calls']} calls | "
                  f"{usage['errors']} call errors | model cost " + ("unknown" if cost is None else f"USD {cost:g}"))
        if "metrics" not in entry:
            print("  " + (entry["skipped"] if "skipped" in entry else "Error - " + entry["error"]))
            continue
        m = entry["metrics"]
        for order, message in entry.get("invalid", {}).items():
            print(f"  {order} invalid prediction (scored as missing) | {message}")
        print(f"  Order precision {percent(m['precision'])} | recall {percent(m['recall'])} | "
              f"{m['true_positives']} matched | {m['false_positives']} false | {m['false_negatives']} missed")
        print(f"  Missed USD {m['missed_cents']/100:,.2f} | excess USD {m['excess_cents']/100:,.2f} | "
              f"exact status {percent(m['status_accuracy'])} | exact amount {percent(m['amount_accuracy'])} | "
              f"both {percent(m['exact_accuracy'])}")
        for d in m["differences"]:
            print(f"  {d['order']} expected {d['expected']} ({d['expected_cents']} cents), "
                  f"got {d['actual']} ({d['actual_cents']} cents)")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=DEFAULT,
                        help="Evidence files and gold.csv with header order,status,amount_cents.")
    parser.add_argument("--predictions", metavar="NAME=FILE.csv", action="append", default=[],
                        help="Compare an external prediction CSV using the same header. Repeatable.")
    parser.add_argument("--model", help="Also run the analyst with this local model profile ID.")
    parser.add_argument("--baselines", action="store_true",
                        help="With --model, run direct LLM and BM25 RAG on structured evidence. "
                             "Up to two extra local calls per order (54 on the bundled data).")
    parser.add_argument("--json", action="store_true", help="Print machine-readable results.")
    args = parser.parse_args(argv)
    try:
        report = evaluate(args.folder, args.predictions, args.model, args.baselines)
    except (OSError, ValueError, csv.Error) as exc:
        if args.json:
            print(json.dumps({"error": str(exc)}))
        else:
            print(str(exc), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, allow_nan=False, indent=2))
    else:
        _display(report)
    runs = report["results"]
    return int(any("error" in r for r in runs) or not any("metrics" in r for r in runs))


if __name__ == "__main__":
    raise SystemExit(main())
