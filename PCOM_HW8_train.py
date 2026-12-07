"""Train and serialize package-level hurdle count estimators."""

import argparse
import json

from pathlib import Path
from collections import Counter

import numpy as np
from sklearn.linear_model import LogisticRegression

import PCOM_HW7_train as core
from PCOM_HW8_ml_benchmark import fit_hurdle
from prediction.predict_hw8 import expected_counts


def train_model(rows, source_hash):
    X, medians, means, scales = core.preprocess(rows)

    Y = np.asarray([r["y"] for r in rows], dtype=float)

    counts = Counter(r["package"] for r in rows)

    weights = np.asarray([
        1.0 / counts[r["package"]] for r in rows
    ])

    weights /= weights.mean()

    estimators = []

    for i in range(Y.shape[1]):
        y = Y[:, i]
        positive = y > 0

        if not positive.any():
            estimators.append({"mode": "zero"})
            continue

        conditional_mean = float(np.average(
            y[positive],
            weights=weights[positive]
        ))

        if positive.all():
            estimators.append({
                "mode": "constant",
                "conditional_mean": conditional_mean
            })
            continue

        classifier = LogisticRegression(
            C=0.1,
            max_iter=2000,
            random_state=42
        )

        classifier.fit(
            X,
            positive.astype(int),
            sample_weight=weights
        )

        estimators.append({
            "mode": "logistic",
            "conditional_mean": conditional_mean,
            "intercept": float(classifier.intercept_[0]),
            "coefficients": classifier.coef_[0].tolist()
        })

    return {
        "model_type": "hurdle_logistic_conditional_mean",
        "model_version": "HW8",
        "schema_version": "PCOM-01 revised 2026-11-23",
        "as_of_cutoff_utc": "2026-07-01T00:00:00Z",
        "latest_training_outcome_end": max(
            r["end"] for r in rows
        ).isoformat(),
        "feature_names": list(core.FEATURES),
        "severities": [
            "low", "moderate", "high", "critical", "unknown"
        ],
        "regularization_C": 0.1,
        "medians": medians.tolist(),
        "means": means.tolist(),
        "scales": scales.tolist(),
        "estimators": estimators,
        "training_examples": len(rows),
        "training_packages": len(counts),
        "positive_examples": sum(any(r["y"]) for r in rows),
        "training_dataset_sha256": source_hash,
        "target_definition": (
            "Distinct new GHSAs affecting eligible stable releases "
            "within the historical release-origin prediction task"
        )
    }


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--history",
        type=Path,
        default=Path(
            "history/hw8_version_aware/historical_examples.csv"
        )
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=Path(
            "prediction/model_hw8_hurdle_candidate.json"
        )
    )

    args = parser.parse_args()

    if args.output.exists():
        raise FileExistsError(args.output)

    rows, audit = core.load_history(
        args.history, core.CUTOFF
    )

    model = train_model(
        rows, audit["source_sha256"]
    )

    serialized = json.dumps(
        model, indent=2, allow_nan=False
    )

    restored = json.loads(serialized)

    reference = fit_hurdle(rows, rows, 0.1)

    predictions = np.asarray([
        expected_counts(r["features"], restored)
        for r in rows
    ])

    np.testing.assert_allclose(
        reference,
        predictions,
        rtol=1e-10,
        atol=1e-12
    )

    if core.sha256(args.history) != audit["source_sha256"]:
        raise ValueError("Training dataset changed")

    args.output.parent.mkdir(
        parents=True, exist_ok=True
    )

    with args.output.open("x", encoding="utf-8") as f:
        f.write(serialized + "\n")

    print("Model:", args.output)
    print("Training examples:", model["training_examples"])
    print("Training packages:", model["training_packages"])
    print("Positive examples:", model["positive_examples"])
    print("Features:", len(model["feature_names"]))
    print("Estimators:", len(model["estimators"]))
    print("Dataset SHA256:", model["training_dataset_sha256"])
    print("Model SHA256:", core.sha256(args.output))

    print(
        "Maximum serialization error:",
        float(np.max(np.abs(reference - predictions)))
    )

    print("TRAINING AND INFERENCE PARITY PASSED")


if __name__ == "__main__":
    main()
