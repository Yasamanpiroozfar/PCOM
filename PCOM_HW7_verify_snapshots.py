"""Optional provenance audit of historical GHSA Git commits used in HW7.

Requires a *full official GitHub Advisory Database clone* on disk.
No network access is performed, and no Git working tree is changed.

Example:
    python PCOM_HW7_verify_snapshots.py --advisory-repo history/advisory-database
"""
from __future__ import annotations
import argparse
import csv
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

CUTOFF = datetime(2026,7,1,tzinfo=timezone.utc)


def utc(s):
    d = datetime.fromisoformat(s.replace('Z','+00:00'))
    if d.tzinfo is None: raise ValueError('Naive timestamp '+s)
    return d.astimezone(timezone.utc)


def git(repo, *args):
    result=subprocess.run(['git','-C',str(repo),*args],capture_output=True,text=True,check=True)
    return result.stdout.strip()


def audit(history, repo):
    if git(repo,'rev-parse','--is-shallow-repository')!='false':
        raise ValueError('Advisory Git mirror must not be shallow')
    origin=git(repo,'remote','get-url','origin').rstrip('/')
    if origin not in ('https://github.com/github/advisory-database.git',
                      'https://github.com/github/advisory-database',
                      'git@github.com:github/advisory-database.git'):
        raise ValueError('Not an official GHSA advisory-database clone')
    cache={}; checked=0; excluded=0; failures=[]
    with history.open(newline='',encoding='utf-8-sig') as f:
        reader=csv.DictReader(f)
        for col in ('history_commit','outcome_commit','forecast_origin','outcome_end'):
            if col not in (reader.fieldnames or []):
                raise ValueError('Missing provenance column '+col)
        for rownum,row in enumerate(reader,2):
            t,end=utc(row['forecast_origin']),utc(row['outcome_end'])
            if end>CUTOFF or t>=CUTOFF:
                excluded+=1;continue
            checked+=1
            for key,limit in [('history_commit',t),('outcome_commit',end)]:
                ref=(row[key] or '').strip()
                if not re.fullmatch(r'[0-9a-fA-F]{40}',ref):
                    failures.append(f'line {rownum}: invalid {key}');continue
                if ref not in cache:
                    try:
                        cache[ref]=utc(git(repo,'show','-s','--format=%cI',ref))
                    except (subprocess.CalledProcessError,ValueError):
                        failures.append(f'line {rownum}: commit not found in clone {ref[:12]}');continue
                ts=cache[ref]
                if ts>limit or ts>=CUTOFF:
                    failures.append(f'line {rownum}: {key} timestamp {ts.isoformat()} later than allowed boundary {limit.isoformat()}')
    out={'source_rows_eligible':checked,'source_rows_excluded_future':excluded,
         'unique_commits_checked':len(cache),'failures_count':len(failures),
         'failures':failures[:50],
         'warning':'Commit date checks are necessary but do not independently prove historical npm metadata immutability.'}
    print(json.dumps(out,indent=2))
    if failures: raise SystemExit('FAIL: historical commit provenance is not pre-cutoff safe')
    print('PASS: available GHSA commit timestamps lie within their observation boundaries')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--history',type=Path,default=Path('history/expanded/historical_examples.csv'))
    p.add_argument('--advisory-repo',type=Path,required=True)
    args=p.parse_args();audit(args.history,args.advisory_repo)

if __name__=='__main__':main()
