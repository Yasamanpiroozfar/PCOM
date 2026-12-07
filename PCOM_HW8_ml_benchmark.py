"""Temporal evaluation of package-level vulnerability count models."""

import argparse
from pathlib import Path
from collections import Counter
from datetime import timedelta

import numpy as np

from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestRegressor

import PCOM_HW7_train as core
from PCOM_HW7_temporal_backtest import iso, errors


def prepare(train, test):
    X, med, mean, scale = core.preprocess(train)

    Xt = np.asarray([r["features"] for r in test])
    Xt = (np.where(np.isfinite(Xt), Xt, med) - mean) / scale

    Y = np.asarray([r["y"] for r in train], dtype=float)

    counts = Counter(r["package"] for r in train)
    weights = np.asarray([
        1.0 / counts[r["package"]] for r in train
    ])

    weights /= weights.mean()

    return X, Xt, Y, weights


def fit_hurdle(train, test, regularization=1.0):
    X, Xt, Y, weights = prepare(train, test)

    output = np.zeros((len(test), Y.shape[1]))

    for i in range(Y.shape[1]):
        y = Y[:, i]
        positive = y > 0

        if not positive.any():
            continue

        conditional_mean = np.average(
            y[positive],
            weights=weights[positive]
        )

        if positive.all():
            probability = np.ones(len(test))
        else:
            classifier = LogisticRegression(
                C=regularization,
                max_iter=2000,
                random_state=42
            )

            classifier.fit(
                X,
                positive.astype(int),
                sample_weight=weights
            )

            probability = classifier.predict_proba(Xt)[:, 1]

        output[:, i] = probability * conditional_mean

    return output


def fit_forest(train, test, depth, leaf):
    X, Xt, Y, weights = prepare(train, test)

    model = RandomForestRegressor(
        n_estimators=250,
        max_depth=depth,
        min_samples_leaf=leaf,
        max_features="sqrt",
        random_state=42,
        n_jobs=2
    )

    model.fit(X, Y, sample_weight=weights)

    return model.predict(Xt)


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--history",
        default="history/expanded/historical_examples.csv"
    )

    args = parser.parse_args()

    rows, audit = core.load_history(
        Path(args.history), core.CUTOFF
    )

    starts = [
        "2023-10-01", "2024-04-01", "2024-10-01",
        "2025-04-01", "2025-10-01", "2026-01-01"
    ]

    pooled = {
        "Zero": [],
        "Poisson": [],
        "Poisson_Softcap": [],
        "Hurdle_C0.1": [],
        "Hurdle_C1": [],
        "RF_depth6_leaf10": [],
        "RF_depth12_leaf10": []
    }

    truths = []

    for date in starts:
        start = iso(date)
        stop = min(start + timedelta(days=180), core.CUTOFF)

        train = [
            r for r in rows
            if core.stable_hash(r["package"]) % 5 != 0
            and r["end"] <= start
        ]

        test = [
            r for r in rows
            if core.stable_hash(r["package"]) % 5 == 0
            and start <= r["origin"] < stop
            and r["end"] <= core.CUTOFF
        ]

        if len(train) < 25 or len(test) < 10:
            continue

        y = np.asarray([r["y"] for r in test])
        truths.append(y)

        pooled["Zero"].append(np.zeros_like(y))

        pooled["Poisson"].append(
            core.predict(core.fit(train, 0.1, False), test)
        )

        pooled["Poisson_Softcap"].append(
            core.predict(core.fit(train, 0.1, True), test)
        )

        pooled["Hurdle_C0.1"].append(
            fit_hurdle(train, test, 0.1)
        )

        pooled["Hurdle_C1"].append(
            fit_hurdle(train, test, 1.0)
        )

        pooled["RF_depth6_leaf10"].append(
            fit_forest(train, test, 6, 10)
        )

        pooled["RF_depth12_leaf10"].append(
            fit_forest(train, test, 12, 10)
        )

        print("Completed window:", date, flush=True)

    truth = np.concatenate(truths)
    positive = np.any(truth > 0, axis=1)

    print("\n========== FINAL BENCHMARK ==========")
    print("Dataset:", args.history)
    print("Evaluated samples:", len(truth))
    print("Positive samples:", positive.sum())

    for name, predictions in pooled.items():
        p = np.concatenate(predictions)

        if not np.isfinite(p).all() or (p < 0).any():
            raise ValueError("Invalid prediction: " + name)

        print("\nModel:", name)

        for metric, value in errors(truth, p).items():
            print(metric, ":", round(value, 8))

        if positive.any():
            print(
                "positive_mean_euclidean:",
                round(float(np.linalg.norm(
                    p[positive] - truth[positive],
                    axis=1
                ).mean()), 8)
            )

        if (~positive).any():
            print(
                "negative_mean_euclidean:",
                round(float(np.linalg.norm(
                    p[~positive] - truth[~positive],
                    axis=1
                ).mean()), 8)
            )


if __name__ == "__main__":
    main()
