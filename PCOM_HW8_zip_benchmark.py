import argparse
from pathlib import Path
from collections import Counter
from datetime import timedelta

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit, gammaln

import PCOM_HW7_train as core
from PCOM_HW7_temporal_backtest import iso, errors


def fit_zip(train, test, alpha=0.1):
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
    inflation = []
    failures = []

    for i in range(5):
        y = Y[:, i]
        zero = y == 0

        if not np.any(y):
            inflation.append(None)
            continue

        def objective(p):
            b, g = p[:-1], p[-1]

            raw = X @ b
            eta = np.clip(raw, -40, 30)
            mu = np.exp(eta)
            pi = expit(g)

            logpi = -np.logaddexp(0, -g)
            logq = -np.logaddexp(0, g)

            ll = logq + y * eta - mu - gammaln(y + 1)
            ll[zero] = np.logaddexp(logpi, logq - mu[zero])

            tau = np.zeros(len(y))
            tau[zero] = expit(g + mu[zero])

            ge = (y - (1 - tau) * mu)
            ge *= (raw > -40) & (raw < 30)

            gb = -(X.T @ (w * ge))
            gb[1:] += alpha * b[1:]

            gg = -np.dot(w, tau - pi)

            loss = -np.dot(w, ll)
            loss += 0.5 * alpha * np.dot(b[1:], b[1:])

            return loss, np.r_[gb, gg]

        initial = np.r_[baseline["weights"][i], -2.0]

        opt = minimize(
            objective,
            initial,
            jac=True,
            method="L-BFGS-B",
            bounds=[(None, None)] * X.shape[1] + [(-12, 6)],
            options={"maxiter": 1000}
        )

        if not opt.success:
            failures.append(core.TARGETS[i])
            result[:, i] = core.predict(baseline, test)[:, i]
            inflation.append(None)
            continue

        pi = expit(opt.x[-1])
        mu = np.exp(np.clip(Xt @ opt.x[:-1], -40, 30))

        result[:, i] = (1 - pi) * mu
        inflation.append(round(float(pi), 6))

    return result, inflation, failures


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
        "Poisson_Softcap": [],
        "ZIP": []
    }

    truths = []
    total_failures = 0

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

        zp, inflation, failures = fit_zip(train, test)

        pooled["ZIP"].append(zp)
        total_failures += len(failures)

        print("\nWindow:", date)
        print("Train:", len(train), "Test:", len(test))
        print("ZIP inflation:", inflation)
        print("ZIP optimizer failures:", failures)

    truth = np.concatenate(truths)

    print("\n========== FINAL BENCHMARK ==========")
    print("Dataset:", args.history)
    print("Evaluated samples:", len(truth))
    print("Positive samples:", np.any(truth > 0, axis=1).sum())
    print("ZIP optimizer failures:", total_failures)

    for name, predictions in pooled.items():
        p = np.concatenate(predictions)

        print("\nModel:", name)

        for metric, value in errors(truth, p).items():
            print(metric, ":", round(value, 8))


if __name__ == "__main__":
    main()
