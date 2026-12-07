"""Temporal evaluation of gradient-boosted count models."""

import argparse
from pathlib import Path
from datetime import timedelta

import numpy as np
from xgboost import XGBRegressor

import PCOM_HW7_train as core
from PCOM_HW7_temporal_backtest import iso, errors
from PCOM_HW8_ml_benchmark import prepare, fit_hurdle


def fit_xgb(train, test, depth, trees):
    X, Xt, Y, weights = prepare(train, test)
    output = np.zeros((len(test), Y.shape[1]))

    for i in range(Y.shape[1]):
        y = Y[:, i]

        if not np.any(y):
            continue

        model = XGBRegressor(
            objective="count:poisson",
            n_estimators=trees,
            max_depth=depth,
            learning_rate=0.03,
            min_child_weight=1,
            max_delta_step=0.7,
            subsample=0.8,
            colsample_bytree=0.8,
            reg_lambda=1.0,
            base_score=float(np.average(y, weights=weights)),
            random_state=42,
            n_jobs=2,
            verbosity=0
        )

        model.fit(X, y, sample_weight=weights)
        output[:, i] = model.predict(Xt)

    return output


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--history",
        default="history/expanded/historical_examples.csv"
    )

    args = parser.parse_args()
    rows, audit = core.load_history(Path(args.history), core.CUTOFF)

    starts = [
        "2023-10-01", "2024-04-01", "2024-10-01",
        "2025-04-01", "2025-10-01", "2026-01-01"
    ]

    pooled = {
        "Zero": [],
        "Poisson": [],
        "Hurdle_C0.1": [],
        "XGB_depth3_trees150": [],
        "XGB_depth4_trees250": []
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

        pooled["Hurdle_C0.1"].append(
            fit_hurdle(train, test, 0.1)
        )

        pooled["XGB_depth3_trees150"].append(
            fit_xgb(train, test, 3, 150)
        )

        pooled["XGB_depth4_trees250"].append(
            fit_xgb(train, test, 4, 250)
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

        for label, mask in [
            ("positive", positive),
            ("negative", ~positive)
        ]:
            if mask.any():
                distance = np.linalg.norm(
                    p[mask] - truth[mask], axis=1
                ).mean()

                print(
                    label + "_mean_euclidean:",
                    round(float(distance), 8)
                )


if __name__ == "__main__":
    main()
