"""Version-aware vulnerability count inference."""

import argparse
import csv
import json
import math

from datetime import datetime, timezone
from pathlib import Path

try:
    from . import predict_hw6 as parsing
except ImportError:
    import predict_hw6 as parsing


MODEL = (
    parsing.ROOT / "prediction/model_hw8_hurdle_candidate.json"
)

CUTOFF = datetime(2026, 7, 1, tzinfo=timezone.utc)


def sigmoid(value):
    if value >= 0:
        return 1.0 / (1.0 + math.exp(-value))

    e = math.exp(value)
    return e / (1.0 + e)


def expected_counts(x, model):
    if model["feature_names"] != list(parsing.MODEL_FEATURES):
        raise ValueError("Invalid feature schema")

    if model["severities"] != list(parsing.old.SEVERITIES):
        raise ValueError("Invalid severity schema")

    if model["as_of_cutoff_utc"] != "2026-07-01T00:00:00Z":
        raise ValueError("Invalid training cutoff")

    if datetime.fromisoformat(
        model["latest_training_outcome_end"]
    ) > CUTOFF:
        raise ValueError("Training outcome exceeds cutoff")

    n = len(model["feature_names"])

    if any(len(v) != n for v in (
        x, model["medians"], model["means"], model["scales"]
    )):
        raise ValueError("Feature dimension mismatch")

    z = []

    for value, median, mean, scale in zip(
        x, model["medians"], model["means"], model["scales"]
    ):
        if not math.isfinite(scale) or scale <= 0:
            raise ValueError("Invalid feature scale")

        if value is None or math.isnan(float(value)):
            value = median

        standardized = (float(value) - mean) / scale

        if not math.isfinite(standardized):
            raise ValueError("Nonfinite standardized feature")

        z.append(standardized)

    if len(model["estimators"]) != 5:
        raise ValueError("Expected five estimators")

    result = []

    for estimator in model["estimators"]:
        mode = estimator["mode"]

        if mode == "zero":
            value = 0.0

        elif mode == "constant":
            value = float(estimator["conditional_mean"])

        elif mode == "logistic":
            coefficients = estimator["coefficients"]

            if len(coefficients) != n:
                raise ValueError("Coefficient dimension mismatch")

            linear = (
                estimator["intercept"]
                + sum(a * b for a, b in zip(coefficients, z))
            )

            value = (
                sigmoid(linear)
                * estimator["conditional_mean"]
            )

        else:
            raise ValueError("Unknown estimator type")

        if not math.isfinite(value) or value < 0:
            raise ValueError("Invalid predicted count")

        result.append(float(value))

    return result


def predict_rows(rows, model_path=MODEL):
    model = json.loads(
        Path(model_path).read_text(encoding="utf-8")
    )

    for row in rows:
        published = parsing.old.timestamp(row["published_at"])

        if published.tzinfo is None or published >= CUTOFF:
            raise ValueError("Input release exceeds cutoff")

    row, version, _ = parsing.choose_row(rows)

    x = parsing.make_features(row, version, model)

    return dict(zip(
        parsing.old.TARGETS,
        expected_counts(x, model)
    ))


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--model", type=Path, default=MODEL)

    args = parser.parse_args()

    rows = parsing.rows_from_csv(
        args.input.read_text(encoding="utf-8-sig")
    )

    result = predict_rows(rows, args.model)

    with args.output.open("x", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=parsing.old.TARGETS
        )
        writer.writeheader()
        writer.writerow(result)

    print("Prediction:", result)


if __name__ == "__main__":
    main()
