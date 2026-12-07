import argparse
from pathlib import Path
from collections import Counter
from datetime import timedelta

import numpy as np
from scipy.optimize import minimize

import PCOM_HW7_train as core
from PCOM_HW7_temporal_backtest import iso, errors


def fit_nb(train, test, dispersion, alpha=0.1):
    X, med, mean, scale = core.preprocess(train)

    Xt = np.asarray([r["features"] for r in test])
    Xt = (np.where(np.isfinite(Xt), Xt, med) - mean) / scale

    X = np.column_stack([np.ones(len(X)), X])
    Xt = np.column_stack([np.ones(len(Xt)), Xt])

    Y = np.asarray([r["y"] for r in train])

    counts = Counter(r["package"] for r in train)
    w = np.asarray([1.0 / counts[r["package"]] for r in train])
    w /= w.sum()

    baseline = core.fit(train, alpha, False)

    result = np.zeros((len(test), 5))
    r = 1.0 / dispersion

    for i in range(5):
        y = Y[:, i]

        if not np.any(y):
            continue

        def objective(b):
            raw = X @ b
            eta = np.clip(raw, -40, 30)
            mu = np.exp(eta)

            q = eta + np.log(dispersion)

            loss = np.dot(
                w,
                (r + y) * np.logaddexp(0, q) - y * q
            )

            loss += 0.5 * alpha * np.dot(b[1:], b[1:])

            residual = (mu - y) / (1 + dispersion * mu)
            residual *= (raw > -40) & (raw < 30)

            grad = X.T @ (w * residual)
            grad[1:] += alpha * b[1:]

            return loss, grad

        opt = minimize(
            objective,
            baseline["weights"][i],
            method="L-BFGS-B",
            jac=True,
            options={"maxiter": 2000, "ftol": 1e-12}
        )

        if not opt.success:
            raise RuntimeError(
                f"NB optimizer failed: {core.TARGETS[i]}"
            )

        result[:, i] = np.exp(
            np.clip(Xt @ opt.x, -40, 30)
        )

    if not np.isfinite(result).all():
        raise ValueError("Nonfinite NB prediction")

    return result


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

    dispersions = [1.0, 10.0, 50.0, 100.0]

    pooled = {
        "Zero": [],
        "Poisson": [],
        "Poisson_Softcap": [],
        **{f"NB_{d:g}": [] for d in dispersions}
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

        for d in dispersions:
            pooled[f"NB_{d:g}"].append(
                fit_nb(train, test, d)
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

        print("\nModel:", name)

        for metric, value in errors(truth, p).items():
            print(metric, ":", round(value, 8))

        if positive.any():
            distance = np.linalg.norm(
                p[positive] - truth[positive], axis=1
            ).mean()

            print("positive_mean_euclidean:",
                  round(float(distance), 8))

        if (~positive).any():
            distance = np.linalg.norm(
                p[~positive], axis=1
            ).mean()

            print("negative_mean_euclidean:",
                  round(float(distance), 8))


if __name__ == "__main__":
    main()
