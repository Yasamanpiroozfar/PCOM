"""Trace historical npm registry capture timestamps used in the HW7 training CSV.

Read-only except an explicit create-only JSON report. A hash/capture timestamp
cannot prove a November 2026 registry response reflects its earlier state.

Run from the repository root:
  python PCOM_HW7_provenance_audit.py
"""
from __future__ import annotations
import argparse
import csv
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CUTOFF = datetime(2026,7,1,tzinfo=timezone.utc)


def parse_date(v):
    if not v: return None
    d = datetime.fromisoformat(v.replace('Z','+00:00'))
    if d.tzinfo is None: raise ValueError('Timestamp without timezone')
    return d.astimezone(timezone.utc)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--history', type=Path, default=ROOT/'history/expanded/historical_examples.csv')
    p.add_argument('--acquisition', type=Path,
                   default=ROOT/'datasets/training/data/provenance/acquisition.json')
    p.add_argument('--screening', type=Path,
                   default=ROOT/'datasets/training/data/provenance/npm-screening.json')
    p.add_argument('--report', type=Path,
                   default=ROOT/'prediction/evaluation_hw7_npm_provenance.json')
    args = p.parse_args()
    if args.report.exists(): p.error('Refusing to overwrite: '+str(args.report))
    lookup = {}
    for path in (args.acquisition,args.screening):
        if not path.is_file(): continue
        obj = json.loads(path.read_text(encoding='utf-8'))
        for package, info in obj.get('packages',{}).items():
            reg = info.get('registry') or {}
            digest = reg.get('stored_sha256')
            if not digest: continue
            stamp = ((reg.get('http') or {}).get('fetched_at'))
            key = (package, digest)
            if key in lookup and lookup[key] != stamp:
                raise ValueError('Conflicting capture timestamps for '+package)
            lookup[key] = stamp
    source_counts, examples = Counter(), 0
    pkg_unknown = set(); pkg_later=set(); pkg_prior=set()
    with args.history.open(newline='',encoding='utf-8-sig') as f:
        reader=csv.DictReader(f)
        for name in ('package','registry_sha256','forecast_origin','outcome_end'):
            if name not in (reader.fieldnames or []):
                raise ValueError('Missing history column '+name)
        for row in reader:
            examples += 1
            name = row['package']; digest=row['registry_sha256']
            stamp = parse_date(lookup.get((name,digest)))
            origin=parse_date(row['forecast_origin'])
            if stamp is None:
                source_counts['unresolved_capture_timestamp'] += 1
                pkg_unknown.add(name)
            elif stamp >= CUTOFF:
                source_counts['captured_at_or_after_cutoff'] += 1
                pkg_later.add(name)
            elif stamp > origin:
                source_counts['captured_after_forecast_origin'] += 1
                pkg_prior.add(name)
            else:
                source_counts['captured_on_or_before_origin'] += 1
    output = {
        'source_rows': examples, 'registry_capture_categories':dict(source_counts),
        'packages_captured_at_or_after_cutoff':len(pkg_later),
        'packages_captured_after_forecast_origin_before_cutoff':len(pkg_prior),
        'packages_with_unresolved_capture_timestamp':len(pkg_unknown),
        'reference_cutoff_utc':CUTOFF.isoformat(),
        'warning': ('This checks when the registry response was captured, not whether individual '
                    'values in that response existed at the forecast origin. Retrospective data are '
                    'not certified leakage-free. The report does not audit npm download availability.')
    }
    args.report.parent.mkdir(parents=True,exist_ok=True)
    with args.report.open('x',encoding='utf-8') as f:
        json.dump(output,f,indent=2,allow_nan=False); f.write('\n')
    print(json.dumps({'status':'PROVENANCE_REVIEW_NOT_CERTIFIED',
                      **output,'report':str(args.report)},indent=2))

if __name__=='__main__':
    main()
