"""Freeze and verify a consistent historical recovery checkpoint."""

import hashlib
import json
import time

from pathlib import Path

import PCOM_HW7_train as core


source = Path("history/hw8_recovered")
output = Path("history/hw8_final_recovered")

if output.exists():
    raise FileExistsError(output)

for attempt in range(10):
    manifest_bytes = (source / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    data = (source / "historical_examples.csv").read_bytes()

    digest = hashlib.sha256(data).hexdigest()

    if (
        digest == manifest["dataset_sha256"]
        and manifest_bytes == (source / "manifest.json").read_bytes()
    ):
        break

    time.sleep(1)
else:
    raise RuntimeError("No consistent recovery checkpoint")

if manifest["examples"] != 3604:
    raise ValueError("Unexpected dataset size")

if not manifest["target_labels_unchanged"]:
    raise ValueError("Unexpected target changes")

if not manifest["non_download_fields_unchanged"]:
    raise ValueError("Unexpected non-download feature changes")

original = Path(
    "history/hw7_partial_recovered/historical_examples.csv"
)

if core.sha256(original) != manifest["input_dataset_sha256"]:
    raise ValueError("Original dataset hash mismatch")

output.mkdir(parents=True, exist_ok=False)

(output / "historical_examples.csv").write_bytes(data)
(output / "manifest.json").write_bytes(manifest_bytes)

core.load_history(
    output / "historical_examples.csv",
    core.CUTOFF
)

print("Dataset SHA256:", digest)
print("Recovered:", manifest["recovered_examples"])
print("Remaining:", manifest["remaining_missing"])
print("FINAL RECOVERY CHECKPOINT VALIDATED")
