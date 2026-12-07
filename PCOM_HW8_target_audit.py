"""Audit historical advisory targets against eligible package releases."""

import csv
import json
import sys

from pathlib import Path
from collections import Counter
from urllib.parse import quote

from semantic_version import Version
from history import build_history as hist
import PCOM_HW7_train as core


ROOT = Path(__file__).resolve().parent
BASE = ROOT / "datasets/training"
HISTORY = ROOT / "history/expanded"

sys.path.insert(0, str(ROOT / "src"))


def semver(value):
    return Version(value.split("+", 1)[0])


def match_range(entry, versions):
    if entry.get("type") not in ("SEMVER", "ECOSYSTEM"):
        return None

    events = entry.get("events", [])

    if not events or len(events) > 2:
        return None

    if any(len(event) != 1 for event in events):
        return None

    if "introduced" not in events[0]:
        return None

    try:
        lower = events[0]["introduced"]
        lower = None if lower == "0" else semver(lower)

        upper = None
        inclusive = False

        if len(events) == 2:
            event = events[1]

            if "fixed" in event:
                upper = semver(event["fixed"])
            elif "last_affected" in event:
                upper = semver(event["last_affected"])
                inclusive = True
            else:
                return None

        if lower is not None and upper is not None:
            if upper < lower:
                return None

        for value in versions:
            v = semver(value)

            if lower is not None and v < lower:
                continue

            if upper is not None:
                if inclusive and v > upper:
                    continue

                if not inclusive and v >= upper:
                    continue

            return True

        return False

    except (ValueError, TypeError, AttributeError):
        return None


def match_advisory(document, package, versions):
    entries = [
        item for item in document.get("affected", [])
        if item.get("package", {}).get("ecosystem") == "npm"
        and item.get("package", {}).get("name") == package
    ]

    if not entries or not versions:
        return "UNKNOWN"

    uncertain = False

    for item in entries:
        explicit = item.get("versions", [])
        ranges = item.get("ranges", [])

        if set(explicit).intersection(versions):
            return "MATCH"

        if not explicit and not ranges:
            uncertain = True

        for entry in ranges:
            result = match_range(entry, versions)

            if result is True:
                return "MATCH"

            if result is None:
                uncertain = True

    return "UNKNOWN" if uncertain else "NO_MATCH"


def registry_source(row, acquisition, screening):
    package = row["package"]

    for sources in (acquisition, screening):
        info = sources.get(package, {}).get("registry", {})

        if (
            info.get("path")
            and info.get("stored_sha256") == row["registry_sha256"]
        ):
            return hist.checked(BASE, info)

    filename = quote(package, safe="") + ".registry.json.gz"

    for directory in (ROOT / "history").glob("*/sources"):
        path = directory / filename

        if path.is_file():
            if hist.sha(path) == row["registry_sha256"]:
                return hist.read(path)

    raise ValueError("Verified registry source unavailable")


def outcome_documents(evidence, archives):
    commit = evidence["outcome_commit"]
    package = evidence["package"]

    for path in (HISTORY / "snapshot-cache").glob(
        commit + "-*.json.gz"
    ):
        bundle = hist.read(path)
        provenance = bundle["provenance"]

        if (
            provenance["commit_sha"] == commit
            and package in provenance["selected_packages"]
        ):
            return {
                r["document"]["id"]: r["document"]
                for r in bundle["records"]
            }

    snapshot = archives.get(
        hist.utc(evidence["outcome_end"]),
        package
    )

    if snapshot.commit_sha != commit:
        raise ValueError("Outcome commit mismatch")

    return {
        key: item.document
        for key, item in snapshot.advisories.items()
    }


def main():
    dataset = HISTORY / "historical_examples.csv"

    core.load_history(dataset, core.CUTOFF)

    with dataset.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    index = {
        (r["package"], hist.utc(r["forecast_origin"])): r
        for r in rows
    }

    evidence = hist.read(HISTORY / "evidence.json")

    acquisition = hist.read(
        BASE / "data/provenance/acquisition.json"
    )["packages"]

    screening = hist.read(
        BASE / "data/provenance/npm-screening.json"
    )["packages"]

    archives = hist.ArchiveSnapshots(BASE)

    positive = [
        r for r in evidence if r.get("target_ids")
    ]

    totals = Counter()
    severity_totals = Counter()
    details = []
    failures = []

    for number, item in enumerate(positive, 1):
        package = item["package"]

        print(
            f"[{number}/{len(positive)}] {package}",
            flush=True
        )

        try:
            origin = hist.utc(item["origin"])
            row = index[(package, origin)]

            registry = registry_source(
                row, acquisition, screening
            )

            if registry.get("name") != package:
                raise ValueError("Registry identity mismatch")

            lower = hist.utc(row["window_start"])

            versions = [
                version
                for _, version, published in hist.releases(registry)
                if lower <= published <= origin
            ]

            documents = outcome_documents(item, archives)

            for ghsa in item["target_ids"]:
                document = documents.get(ghsa)

                status = (
                    match_advisory(document, package, versions)
                    if document is not None
                    else "UNKNOWN"
                )

                severity = (
                    document.get("database_specific", {})
                    .get("severity", "unknown").lower()
                    if document is not None
                    else "unknown"
                )

                totals[status] += 1
                severity_totals[(severity, status)] += 1

                details.append({
                    "package": package,
                    "origin": item["origin"],
                    "ghsa_id": ghsa,
                    "severity": severity,
                    "eligible_versions": len(versions),
                    "status": status
                })

        except (OSError, ValueError, KeyError) as error:
            totals["UNKNOWN"] += len(item["target_ids"])

            failures.append({
                "package": package,
                "origin": item["origin"],
                "target_ids": item["target_ids"],
                "reason": str(error)
            })

    expected = sum(len(r["target_ids"]) for r in positive)

    if sum(totals.values()) != expected:
        raise ValueError("Advisory audit count mismatch")

    report = {
        "positive_examples": len(positive),
        "audited_advisories": expected,
        "results": dict(totals),
        "severity_results": {
            f"{severity}_{status}": count
            for (severity, status), count
            in severity_totals.items()
        },
        "failures": failures,
        "details": details
    }

    output = (
        ROOT / "prediction/hw8_target_audit.json"
    )

    with output.open("x", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
        f.write("\n")

    print("\nTARGET AUDIT RESULTS")
    print("Total:", expected)

    for status in ("MATCH", "NO_MATCH", "UNKNOWN"):
        print(status + ":", totals[status])

    print("Failures:", len(failures))
    print("Report:", output)


if __name__ == "__main__":
    main()
