"""Recover missing historical npm download features."""

import argparse
import csv
import io
import json
import math
import shutil
import re

from pathlib import Path
from collections import defaultdict
from urllib.parse import quote

import PCOM_HW7_train as core
from history import build_history as hist


ROOT = Path(__file__).resolve().parent
HISTORY = ROOT / "history"
BASE = ROOT / "datasets/training"

SOURCE = (
    HISTORY / "hw7_partial_recovered" /
    "historical_examples.csv"
)

OUTPUT = HISTORY / "hw8_recovered"

DOWNLOAD_FIELDS = {
    "log_downloads_per_day",
    "download_coverage",
    "downloads_sha256"
}


def missing(value):
    return value.strip().lower() in ("", "null")


def reuse_cache(package, output):
    prefix = quote(package, safe="") + "."
    destination = output / "sources"
    destination.mkdir(parents=True, exist_ok=True)

    directories = [HISTORY / "expanded" / "sources"]

    directories.extend(
        p for p in sorted(HISTORY.glob("*/sources"))
        if p not in directories
        and p.resolve() != destination.resolve()
    )

    for directory in directories:
        if not directory.is_dir():
            continue

        for source in directory.glob(prefix + "*"):
            suffix = source.name[len(prefix):]

            valid = (
                suffix == "registry.json.gz"
                or re.fullmatch(
                    r"\d{4}-\d{2}-\d{2}_"
                    r"\d{4}-\d{2}-\d{2}\.downloads\.json\.gz",
                    suffix
                )
            )

            if not valid or not source.is_file():
                continue

            target = destination / source.name

            if not target.exists():
                shutil.copy2(source, target)


def save(rows, original, fields, output, client, failures):
    if len(rows) != len(original):
        raise ValueError("Dataset row count changed")

    for old, new in zip(original, rows):
        for field in fields:
            if field not in DOWNLOAD_FIELDS:
                if old[field] != new[field]:
                    raise ValueError(
                        f"Unexpected field modification: {field}"
                    )

    recovered = sum(
        missing(a["log_downloads_per_day"])
        and not missing(b["log_downloads_per_day"])
        for a, b in zip(original, rows)
    )

    remaining = sum(
        missing(r["log_downloads_per_day"])
        for r in rows
    )

    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields)

    writer.writeheader()
    writer.writerows(rows)

    path = output / "historical_examples.csv"

    hist.atomic_bytes(
        path, buffer.getvalue().encode("utf-8")
    )

    manifest = {
        "examples": len(rows),
        "dataset_sha256": core.sha256(path),
        "input_dataset_sha256": core.sha256(SOURCE),
        "recovered_examples": recovered,
        "remaining_missing": remaining,
        "target_labels_unchanged": True,
        "non_download_fields_unchanged": True,
        "download_statistics": dict(client.stats),
        "failures": failures
    }

    hist.atomic_bytes(
        output / "manifest.json",
        (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    )

    return manifest


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--request-interval",
        type=float,
        default=3.0
    )

    parser.add_argument(
        "--limit-packages",
        type=int,
        default=0
    )

    args = parser.parse_args()

    if (
        not math.isfinite(args.request_interval)
        or args.request_interval < 0
        or args.limit_packages < 0
    ):
        parser.error("Invalid acquisition parameters")

    core.load_history(SOURCE, core.CUTOFF)

    with SOURCE.open(
        encoding="utf-8-sig", newline=""
    ) as f:
        reader = csv.DictReader(f)
        original = list(reader)
        fields = reader.fieldnames

    rows = [dict(r) for r in original]

    groups = defaultdict(list)

    for row in rows:
        if missing(row["log_downloads_per_day"]):
            groups[row["package"]].append(row)

    packages = sorted(
        groups,
        key=lambda p: (-len(groups[p]), p)
    )

    if args.limit_packages:
        packages = packages[:args.limit_packages]

    acquisition = hist.read(
        BASE / "data/provenance/acquisition.json"
    )["packages"]

    screening = hist.read(
        BASE / "data/provenance/npm-screening.json"
    )["packages"]

    decisions = hist.read(
        BASE / "data/corrected/package-decisions.json"
    )

    start = min(
        hist.utc(r["window_start"]) for r in rows
    )

    client = hist.DownloadClient(
        interval=args.request_interval
    )

    failures = []
    OUTPUT.mkdir(parents=True, exist_ok=True)

    print("Packages:", len(packages), flush=True)

    try:
        for index, package in enumerate(packages, 1):
            print(
                f"[{index}/{len(packages)}] {package}",
                flush=True
            )

            try:
                reuse_cache(package, OUTPUT)

                registry, reg_hash, downloads, dl_hash = (
                    hist.package_sources(
                        BASE,
                        acquisition,
                        screening,
                        package,
                        OUTPUT,
                        package not in decisions,
                        True,
                        start,
                        core.CUTOFF,
                        client
                    )
                )

                if registry.get("name") != package:
                    raise ValueError("Registry identity mismatch")

                recovered = 0

                for row in groups[package]:
                    if row["registry_sha256"] != reg_hash:
                        failures.append({
                            "package": package,
                            "origin": row["forecast_origin"],
                            "reason": "Registry hash mismatch"
                        })
                        continue

                    lower = hist.utc(row["window_start"])
                    upper = hist.utc(row["window_end"])
                    origin = hist.utc(row["forecast_origin"])

                    observations = []

                    for item in downloads:
                        day = hist.utc(
                            item["day"] + "T00:00:00Z"
                        )

                        if (
                            lower <= day < upper
                            and day + hist.DAY <= origin
                        ):
                            observations.append(
                                item["downloads"]
                            )

                    if not observations:
                        continue

                    rate = (
                        sum(observations) / len(observations)
                    )

                    row["log_downloads_per_day"] = str(
                        math.log1p(rate)
                    )

                    row["download_coverage"] = str(
                        len(observations) / 365
                    )

                    row["downloads_sha256"] = dl_hash
                    recovered += 1

                print(
                    "Recovered rows:", recovered,
                    flush=True
                )

            except (OSError, ValueError, KeyError) as error:
                failures.append({
                    "package": package,
                    "reason": str(error)
                })

                print(
                    "Acquisition failure:", error,
                    flush=True
                )

            if index % 10 == 0:
                report = save(
                    rows, original, fields,
                    OUTPUT, client, failures
                )

                print(
                    "Checkpoint:",
                    report["recovered_examples"],
                    "recovered rows",
                    flush=True
                )

            if client.blocked:
                print(
                    "Acquisition paused by rate limit.",
                    flush=True
                )
                break

    except KeyboardInterrupt:
        print("Acquisition interrupted.", flush=True)

    finally:
        report = save(
            rows, original, fields,
            OUTPUT, client, failures
        )

        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
