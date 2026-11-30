"""Check the HW7 release inputs and (optionally) stage an explicit allowlist.

No commit, push, tag, network request, or VM change is made.
Run first with no arguments; inspect reported files before using --stage.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CUTOFF = datetime(2026,7,1,tzinfo=timezone.utc)
FILES = (
    'README_HW7.md', 'docs/HW7_requirements_audit.md',
    'docs/HW7_release_checklist.md',
    'PCOM_HW7_train.py', 'PCOM_HW7_verify_snapshots.py',
    'PCOM_HW7_compare_ghsa_only.py', 'PCOM_HW7_temporal_backtest.py',
    'PCOM_HW7_provenance_audit.py', 'PCOM_HW7_release_preflight.py',
    'Dockerfile.hw7', 'requirements_hw7_train.txt', 'requirements_hw7_test.txt',
    'hw7_api/__init__.py', 'hw7_api/main.py',
    'prediction/predict_hw7.py', 'prediction/model_hw7_cutoff.json',
    'prediction/model_hw7_softcap.json', 'prediction/evaluation_hw7_cutoff.json',
    'tests/test_hw7_contract.py', 'tests/test_hw7_model_integrity.py',
    'history/expanded/historical_examples.csv', 'history/expanded/manifest.json',
)
OPTIONAL = ('prediction/model_hw7_ghsa_candidate.json',
            'prediction/evaluation_hw7_ghsa_candidate.json',
            'prediction/evaluation_hw7_temporal_backtest.json',
            'prediction/evaluation_hw7_npm_provenance.json')


def git(*args):
    return subprocess.check_output(['git','-C',str(ROOT),*args],text=True).strip()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage',action='store_true',help='Explicitly stage only reviewed HW7 paths')
    a=parser.parse_args()
    if git('rev-parse','--show-toplevel').replace('\\','/').casefold() != str(ROOT).replace('\\','/').casefold():
        parser.error('Run this file from the actual PCOM repository root')
    missing = [x for x in FILES if not (ROOT/x).is_file()]
    if missing: parser.error('Missing required files: '+', '.join(missing))
    raw = json.loads((ROOT/'prediction/model_hw7_cutoff.json').read_text(encoding='utf-8'))
    soft = json.loads((ROOT/'prediction/model_hw7_softcap.json').read_text(encoding='utf-8'))
    report = json.loads((ROOT/'prediction/evaluation_hw7_cutoff.json').read_text(encoding='utf-8'))
    manifest=json.loads((ROOT/'history/expanded/manifest.json').read_text(encoding='utf-8'))
    digest=hashlib.sha256((ROOT/'history/expanded/historical_examples.csv').read_bytes()).hexdigest()
    expected=[2.,7.,4.,2.,0.]
    if digest != manifest['dataset_sha256'] or digest != soft['training_dataset_sha256']:
        raise ValueError('Historical source hash mismatch: abort release')
    if report['cutoff_audit']['source_sha256'] != digest:
        raise ValueError('Evaluation report source digest differs')
    for model in (raw,soft):
        if model['as_of_cutoff_utc'] != '2026-07-01T00:00:00Z':
            raise ValueError('Invalid model cutoff')
        if datetime.fromisoformat(model['latest_training_outcome_end']) > CUTOFF:
            raise ValueError('Training target after cutoff')
        if len(model['weights']) != 5 or len(model['feature_names']) != 14:
            raise ValueError('Model dimensions incorrect')
    if soft['weights'] != raw['weights']:
        raise ValueError('Soft-cap model changed learned weights')
    if soft['postprocess'] != {'method':'soft_tanh_train_max','caps':expected}:
        raise ValueError('Unexpected soft-cap method or severity caps')
    if soft.get('deployment_variant') != 'poisson_alpha_0.1_softcap':
        raise ValueError('Missing documented deployment variant')
    if report['selected'] != 'poisson_alpha_0.1_raw':
        raise ValueError('Selected raw model metadata unexpectedly changed')
    if "MODEL = parsing.ROOT / 'prediction/model_hw7_softcap.json'" not in (ROOT/'prediction/predict_hw7.py').read_text():
        raise ValueError('Predictor does not use the reviewed deployment artifact')
    staged_now=git('diff','--cached','--name-only').splitlines()
    unexpected=[x for x in staged_now if x not in set(FILES+OPTIONAL)]
    if unexpected: raise ValueError('Unrelated files already staged: '+', '.join(unexpected))
    stage_list=list(FILES)+[f for f in OPTIONAL if (ROOT/f).is_file()]
    print('Release source hash: '+digest)
    print('Model selected by training: '+report['selected'])
    print('Deployment postprocessor: '+soft['postprocess']['method'])
    print('Staged unrelated files: 0')
    print('Allowlisted files: '+str(len(stage_list)))
    print('NOTE: This does not prove retrospective npm features leakage-free,')
    print('and does not confirm a real VM/Compy upload or improved score.')
    if a.stage:
        subprocess.run(['git','-C',str(ROOT),'add','--',*stage_list],check=True)
        print('\nGit staged diff summary:')
        print(git('diff','--cached','--stat'))
    else:
        print('Dry run only; no files staged. Use --stage only after review.')

if __name__ == '__main__':
    main()
