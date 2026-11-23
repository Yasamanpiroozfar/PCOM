"""Create an isolated HW6 soft-capped HW5 Poisson candidate, using TRAIN labels only.

Run from PCOM repository root:
    python PCOM_HW6_make_softcap_candidate.py

This script does NOT retrain the coefficients: original model.json is the learned
HW5 estimator; this candidate adds a train-derived output transform. It leaves the baseline model and API code unchanged.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from prediction import train_hw6 as hw6
from prediction import predict as old

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'datasets/training/data/corrected/training-records.csv'
SOURCE_MODEL = ROOT / 'prediction/model.json'
DEST = ROOT / 'prediction/model_hw6_softcap_candidate.json'


def main():
    if DEST.exists():
        raise FileExistsError(f'Refusing to overwrite existing candidate: {DEST}')
    for path in (DATA, SOURCE_MODEL):
        if not path.is_file():
            raise FileNotFoundError(path)
    (train, val, test), _ = hw6.historical.original_splits(DATA)
    if len(train) != 480 or not val or not test:
        raise ValueError('Unexpected original split; review before creating any model')
    names = [r[0] for r in train]
    if len(set(names)) != len(names) or set(names) & ({r[0] for r in val} | {r[0] for r in test}):
        raise ValueError('Overlapping package names in original split')
    y = np.asarray([r[2] for r in train], dtype=float)
    if y.shape != (480, 5) or not np.isfinite(y).all() or np.any(y < 0):
        raise ValueError('Unexpected or invalid target array')
    caps = np.max(y, axis=0)
    model = json.loads(SOURCE_MODEL.read_text(encoding='utf-8'))
    if model.get('feature_names') != list(old.FEATURES) or model.get('severities') != list(old.SEVERITIES):
        raise ValueError('Original model feature/target schema mismatch')
    if len(model.get('weights', [])) != 5:
        raise ValueError('Original model has wrong number of target estimators')
    if 'postprocess' in model:
        raise ValueError('Source model already has a postprocessor')
    model['postprocess'] = {
        'method': 'soft_tanh_train_max',
        'caps': [float(v) for v in caps],
        'source': 'maximum observed severity target in original 480 TRAIN packages',
        'data_sha256': hashlib.sha256(DATA.read_bytes()).hexdigest(),
        'original_model_sha256': hashlib.sha256(SOURCE_MODEL.read_bytes()).hexdigest(),
        'competition_purl_feature': 'always impute version-major as missing at inference',
        'note': 'Caps are empirical safeguards, NOT guaranteed bounds on future GHSA counts.'
    }
    DEST.parent.mkdir(parents=True, exist_ok=True)
    with DEST.open('x', encoding='utf-8') as f:
        json.dump(model, f, indent=2, allow_nan=False)
        f.write('\n')
    print('SAVED:', DEST)
    print('Caps from original TRAIN:', caps.tolist())
    print('Validation/test targets used for caps: NO')
    print('HW5 model.json modified: NO')
    print('Inference entrypoint: hw6_api.main_softcap:app')


if __name__ == '__main__':
    main()
