"""Build a version-aware historical target dataset."""

import argparse
import csv
import json

from pathlib import Path
from collections import Counter

import PCOM_HW7_train as core


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "prediction/hw8_target_audit.json"
EVIDENCE = ROOT / "history/expanded/evidence.json"

SEVERITIES = ("low", "moderate", "high", "critical", "unknown")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def key(package, origin):
    return package, core.utc(origin)


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--history",
        default="history/hw7_partial_recovered/historical_examples.csv"
    )

    parser.add_argument(
        "--output",
        default="history/hw8_version_aware"
    )

    args = parser.parse_args()

    source = ROOT / args.history
    output = ROOT / args.output

    if output.exists():
        raise FileExistsError(output)

    core.load_history(source, core.CUTOFF)
    source_hash = core.sha256(source)

    with source.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        original = list(reader)
        fields = reader.fieldnames

    rows = [dict(r) for r in original]

    evidence = read_json(EVIDENCE)
    audit = read_json(AUDIT)

    if audit["failures"] or audit["results"].get("UNKNOWN", 0):
        raise ValueError("Unresolved target audit records")

    details = {}

    for item in audit["details"]:
        identifier = (
            key(item["package"], item["origin"]),
            item["ghsa_id"]
        )

        if identifier in details:
            raise ValueError("Duplicate advisory audit record")

        details[identifier] = item

    evidence_index = {
        key(r["package"], r["origin"]): r
        for r in evidence
    }

    if len(evidence_index) != len(evidence):
        raise ValueError("Duplicate evidence record")

    removed = []
    used = set()
    changed_rows = 0

    before = Counter()
    after = Counter()

    for row in rows:
        k = key(row["package"], row["forecast_origin"])
        entry = evidence_index[k]

        if row["outcome_commit"] != entry["outcome_commit"]:
            raise ValueError("Outcome commit mismatch")

        counts = Counter()
        exclusions = Counter()
        retained = []

        for ghsa in entry["target_ids"]:
            identifier = (k, ghsa)
            item = details[identifier]
            used.add(identifier)

            severity = item["severity"]

            if severity not in SEVERITIES:
                severity = "unknown"

            counts[severity] += 1

            if item["status"] == "NO_MATCH":
                exclusions[severity] += 1
                removed.append(item)

            elif item["status"] == "MATCH":
                retained.append(ghsa)

            else:
                raise ValueError("Invalid audit status")

        if exclusions:
            changed_rows += 1

        for severity in SEVERITIES:
            field = f"target_ghsa_{severity}_count_90d"
            previous = int(row[field])

            if previous != counts[severity]:
                raise ValueError(
                    f"Target evidence mismatch: {k} {severity}"
                )

            updated = previous - exclusions[severity]

            if updated < 0:
                raise ValueError("Negative corrected target")

            row[field] = str(updated)

            before[severity] += previous
            after[severity] += updated

        entry["target_ids"] = retained

    if used != set(details):
        raise ValueError("Unused advisory audit records")

    if len(rows) != len(evidence_index):
        raise ValueError("Dataset/evidence row count mismatch")

    for old, new in zip(original, rows):
        for field in fields:
            if field not in core.TARGETS:
                if old[field] != new[field]:
                    raise ValueError("Unexpected feature change")

    if len(removed) != 8 or changed_rows != 7:
        raise ValueError("Unexpected target correction count")

    if core.sha256(source) != source_hash:
        raise ValueError("Input dataset changed during processing")

    output.mkdir(parents=True, exist_ok=False)
    dataset = output / "historical_examples.csv"

    with dataset.open("x", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    (output / "evidence.json").write_text(
        json.dumps(evidence, indent=2) + "\n",
        encoding="utf-8"
    )

    report = {
        "examples": len(rows),
        "dataset_sha256": core.sha256(dataset),
        "input_dataset_sha256": source_hash,
        "audit_sha256": core.sha256(AUDIT),
        "original_evidence_sha256": core.sha256(EVIDENCE),
        "corrected_evidence_sha256": core.sha256(
            output / "evidence.json"
        ),
        "target_definition": (
            "Distinct new GHSAs affecting at least one eligible "
            "stable release published by the historical forecast origin"
        ),
        "removed_advisories": len(removed),
        "changed_rows": changed_rows,
        "severity_totals_before": dict(before),
        "severity_totals_after": dict(after),
        "positive_examples_before": sum(
            any(int(r[t]) > 0 for t in core.TARGETS)
            for r in original
        ),
        "positive_examples_after": sum(
            any(int(r[t]) > 0 for t in core.TARGETS)
            for r in rows
        ),
        "features_unchanged": True,
        "input_dataset_unchanged": True,
        "limitations": [
            "Historical release-origin prediction windows retained.",
            "Competition aggregation semantics require confirmation."
        ],
        "removed_advisory_details": removed
    }

    (output / "manifest.json").write_text(
        json.dumps(report, indent=2) + "\n",
        encoding="utf-8"
    )

    core.load_history(dataset, core.CUTOFF)

    print(json.dumps(report, indent=2))
    print("\nDATASET VALIDATION PASSED")


if __name__ == "__main__":
    main()
