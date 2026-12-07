"""Build additional release-origin training examples without changing the official CSV."""
import argparse
import bisect
import csv
import gzip
import hashlib
import json
import math
import re
import subprocess
import sys
import tempfile
import time
import os
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

SEVERITIES = ('low', 'moderate', 'high', 'critical', 'unknown')
TARGETS = [f'target_ghsa_{s}_count_90d' for s in SEVERITIES]
FEATURES = ['log_age_days', 'log_version_major', 'log_dependency_count',
            'log_dev_dependency_count', 'log_file_count', 'log_unpacked_size',
            'log_stable_releases', 'log_downloads_per_day', 'download_coverage',
            *[f'log_prior_{s}' for s in SEVERITIES], 'log_recent_ghsa']
META = ['package', 'purl', 'forecast_origin', 'window_start', 'window_end',
        'outcome_end', 'history_commit', 'outcome_commit', 'registry_sha256',
        'downloads_sha256', 'source']
DAY = timedelta(days=1)
HORIZON = timedelta(days=90)
UTC = timezone.utc


def utc(s):
    t = datetime.fromisoformat(s.replace('Z', '+00:00'))
    if t.tzinfo is None:
        raise ValueError('Missing timezone')
    return t.astimezone(UTC)


def iso(t):
    return t.isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()) if path.suffix == '.gz' else path.read_bytes())


def checked(base, info):
    path = base / info['path']
    if sha(path) != info['stored_sha256']:
        raise ValueError('Source hash mismatch: ' + str(path))
    return read(path)


def stable(v):
    m = re.fullmatch(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:\+[0-9A-Za-z.-]+)?', v)
    return tuple(map(int, m.groups())) if m else None


def months_before(t, months):
    m = t.year * 12 + t.month - 1 - months
    return datetime(m // 12, m % 12 + 1, 1, tzinfo=UTC)


def releases(registry):
    result = []
    created = utc(registry['time']['created'])
    for version in set(registry['time']) | set(registry['versions']):
        key = stable(version)
        if key is None:
            continue
        if version not in registry['time']:
            raise ValueError('Stable release without timestamp: ' + version)
        t = utc(registry['time'][version])
        if t < created:
            raise ValueError('Release before creation')
        result.append((key, version, t))
    return result


def select_anchor(items, start, cutoff):
    eligible = [v for v in items if start <= v[2] < cutoff]
    if not eligible:
        return None
    top = max(v[0] for v in eligible)
    matches = [v for v in eligible if v[0] == top]
    if len(matches) != 1:
        raise ValueError('Ambiguous highest stable SemVer')
    return matches[0]


def get_features(registry, items, anchor, start, cutoff, downloads, history, package):
    key, v, t = anchor
    version = registry['versions'].get(v)
    if version is None:
        raise ValueError('Missing anchor manifest: ' + v)
    def log(x): return None if x is None else math.log1p(x)
    def count(field):
        value = version.get(field, {})
        if not isinstance(value, dict):
            raise ValueError('Invalid dependency map: ' + field)
        return len(value)
    def optional(field):
        value = version.get('dist', {}).get(field)
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError('Invalid dist field: ' + field)
        return value
    history.require_package(package)
    prior = [a for a in history.advisories.values() if package in a.packages and a.published < t and a.active_before(t)]
    prior_counts = Counter(a.severity for a in prior)
    seen_days = {}
    for item in downloads:
        d = utc(item['day'] + 'T00:00:00Z')
        n = item['downloads']
        if type(n) is not int or n < 0 or d in seen_days:
            raise ValueError('Invalid or duplicate download observation')
        if start <= d < cutoff and d + DAY <= t:
            seen_days[d] = n
    days = len(seen_days)
    # No observation is missing, not a known zero download count.
    rate = sum(seen_days.values()) / days if days else None
    release_count = sum(start <= item[2] <= t for item in items)
    return [log((t - utc(registry['time']['created'])).total_seconds() / 86400),
            log(key[0]), log(count('dependencies')), log(count('devDependencies')),
            log(optional('fileCount')), log(optional('unpackedSize')), log(release_count),
            log(rate), days / 365 if days else None,
            *[log(prior_counts[s]) for s in SEVERITIES],
            log(sum(a.published >= months_before(cutoff, 3) for a in prior))]


def get_targets(history, outcome, package, t):
    history.require_package(package)
    outcome.require_package(package)
    end = t + HORIZON
    if history.observed_before != t or outcome.observed_before != end:
        raise ValueError('Snapshot boundary mismatch')
    matched = [a for a in outcome.advisories.values() if package in a.packages
               and t <= a.published < end and a.active_before(end)
               and a.ghsa_id not in history.all_ghsa_ids]
    counts = Counter(a.severity for a in matched)
    return [counts[s] for s in SEVERITIES], sorted(a.ghsa_id for a in matched)


class ArchiveSnapshots:
    """Reuse a later archived resolution only when its commit is strictly earlier than T."""
    def __init__(self, base):
        self.base = base
        self.manifest = read(base / 'data/provenance/release-acquisition.json')
        if self.manifest.get('final_source_binding_sealed') is not True:
            raise ValueError('Existing archive source binding not sealed')
        self.entries = sorted((utc(k), k, v) for k, v in self.manifest['snapshots'].items())
        self.dates = [e[0] for e in self.entries]
        self.cache = {}

    def resolve(self, t):
        i = bisect.bisect_left(self.dates, t)
        if i == len(self.entries):
            return None
        _, key, info = self.entries[i]
        return (key, info) if utc(info['commit']['committed_at']) < t else None

    def get(self, t, package):
        from pcom01.advisories import restore_snapshot
        from pcom01.release import _snapshot
        from pcom01.git_evidence import verification_session
        resolution = self.resolve(t)
        if resolution is None:
            raise ValueError('No retained exact historical commit evidence')
        key, info = resolution
        if key not in self.cache:
            @verification_session
            def verified():
                return _snapshot(self.base, self.manifest, key)
            # Check original Git object binding before reusing the bundle.
            verified()
            if len(self.cache) >= 8:
                self.cache.pop(next(iter(self.cache)))
            self.cache[key] = read(self.base / info['bundle_path'])
        bundle = self.cache[key]
        if package not in bundle['provenance']['selected_packages']:
            raise ValueError('Package absent from retained snapshot selection')
        provenance = dict(bundle['provenance'])
        provenance['observed_before'] = iso(t)
        # Restore the same immutable tree against the new, exact time boundary.
        result = restore_snapshot(bundle['records'], provenance)
        result.require_package(package)
        return result


class GitSnapshots:
    """Resolve new historical boundaries from a complete official GHSA main history."""
    def __init__(self, git, packages, cache):
        self.git = str(git.resolve())
        self.packages = sorted(packages)
        self.cache = cache
        cache.mkdir(parents=True, exist_ok=True)
        if self.run('rev-parse', '--is-shallow-repository').strip() != 'false':
            raise ValueError('Use a full, non-shallow advisory-database clone')
        remote = self.run('remote', 'get-url', 'origin').strip().rstrip('/')
        if remote not in ('https://github.com/github/advisory-database.git', 'https://github.com/github/advisory-database', 'git@github.com:github/advisory-database.git'):
            raise ValueError('Advisory mirror origin is not the official repository')
        ref = 'refs/remotes/origin/main'
        try:
            self.tip = self.run('rev-parse', ref).strip()
        except subprocess.CalledProcessError:
            self.tip = self.run('rev-parse', 'refs/heads/main').strip()
        log = self.run('log', '--first-parent', '--format=%H%x09%ct', self.tip)
        entries = [(int(t), c) for c, t in (line.split('\t') for line in reversed(log.splitlines()))]
        if any(a[0] > b[0] for a, b in zip(entries, entries[1:])):
            raise ValueError('Non-monotone commit dates; explicit resolution audit required')
        self.entries = entries
        self.times = [t for t, _ in entries]
        self.package_hash = hashlib.sha256('\n'.join(self.packages).encode()).hexdigest()[:16]

    def run(self, *args):
        return subprocess.check_output(['git', '-C', self.git, *args], text=True)

    def get(self, t, package):
        from pcom01.advisories import load_snapshot_archive, restore_snapshot
        i = bisect.bisect_left(self.times, t.timestamp()) - 1
        if i < 0 or t.timestamp() > self.times[-1]:
            raise ValueError('Boundary not covered by pinned Git history')
        sec, commit = self.entries[i]
        file = self.cache / f'{commit}-{self.package_hash}.json.gz'
        if file.exists():
            bundle = read(file)
            if bundle['provenance']['commit_sha'] != commit or sorted(bundle['provenance']['selected_packages']) != self.packages:
                raise ValueError('Snapshot cache binding mismatch')
        else:
            with tempfile.TemporaryDirectory() as tmp:
                tar = Path(tmp) / 'snapshot.tar'
                with tar.open('wb') as f:
                    subprocess.run(['git', '-C', self.git, 'archive', '--format=tar',
                                    f'--prefix=advisory-database-{commit}/', commit,
                                    'advisories/github-reviewed'], stdout=f, check=True)
                # Use the first boundary after the commit for cache creation, then restore at T.
                snapshot = load_snapshot_archive(tar, self.packages, iso(t), commit,
                                                 iso(datetime.fromtimestamp(sec, UTC)))
                records = [{'source_path': a.source_path, 'document': a.document} for a in snapshot.advisories.values()]
                records.extend(snapshot.rejected_records)
                bundle = {'provenance': snapshot.provenance(), 'records': records}
                atomic_bytes(file, gzip.compress(json.dumps(bundle, separators=(',', ':')).encode(), mtime=0))
        provenance = dict(bundle['provenance'])
        provenance['observed_before'] = iso(t)
        result = restore_snapshot(bundle['records'], provenance)
        result.require_package(package)
        return result


class DownloadClient:
    """Serial, paced requests; honor Retry-After and stop network on repeated 429."""
    def __init__(self, interval=1.5, attempts=4, max_wait=120, sleeper=time.sleep, opener=urlopen):
        self.interval, self.attempts, self.max_wait = interval, attempts, max_wait
        self.sleep, self.opener = sleeper, opener
        self.last_request = None
        self.blocked = False
        self.stats = Counter()

    def retry_delay(self, error, attempt):
        header = error.headers.get('Retry-After') if error.headers else None
        if header:
            try:
                return max(0., float(header))
            except ValueError:
                try:
                    return max(0., (parsedate_to_datetime(header) - datetime.now(UTC)).total_seconds())
                except (ValueError, TypeError):
                    pass
        return min(15 * 2**attempt, self.max_wait)

    def fetch(self, url):
        if self.blocked:
            raise OSError('Network paused after repeated npm rate limiting; cached data still used')
        request = Request(url, headers={'User-Agent': 'PCOM-history-research/1.1', 'Accept': 'application/json'})
        for attempt in range(self.attempts):
            if self.last_request is not None:
                wait = self.interval - (time.monotonic() - self.last_request)
                if wait > 0:
                    self.sleep(wait)
            self.last_request = time.monotonic()
            self.stats['http_requests'] += 1
            try:
                with self.opener(request, timeout=90) as response:
                    return response.read()
            except (HTTPError, URLError, TimeoutError) as error:
                code = getattr(error, 'code', None)
                if code == 429:
                    self.stats['rate_limited_responses'] += 1
                if code is not None and code not in (429, 500, 502, 503, 504):
                    raise
                delay = self.retry_delay(error, attempt) if isinstance(error, HTTPError) else min(15 * 2**attempt, self.max_wait)
                if attempt == self.attempts - 1 or delay > self.max_wait:
                    if code == 429:
                        self.blocked = True
                        print('npm rate limit persists; remaining network requests disabled for this run.', file=sys.stderr, flush=True)
                    raise
                print(f'npm temporary error ({code or "connection"}); retry in {delay:.1f}s', file=sys.stderr, flush=True)
                self.sleep(delay)


def atomic_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def acquire(url, path, client):
    if not path.exists():
        data = client.fetch(url)
        json.loads(data)
        atomic_bytes(path, gzip.compress(data, mtime=0))
    return read(path), sha(path)


def validate_downloads(obj, package, lower, upper):
    if obj.get('package') != package or not isinstance(obj.get('downloads'), list):
        raise ValueError('Unexpected npm downloads payload')
    result = {}
    for item in obj['downloads']:
        d = utc(item['day'] + 'T00:00:00Z')
        n = item['downloads']
        if not lower <= d <= upper or type(n) is not int or n < 0 or item['day'] in result:
            raise ValueError('Invalid, duplicate, or out-of-range download observation')
        result[item['day']] = item
    return result


def package_sources(base, acquisition, screening, package, output, extra, acquire_downloads, start, end, client):
    if package in acquisition:
        info = acquisition[package]
        registry = checked(base, info['registry'])
        reg_hash = info['registry']['stored_sha256']
        original = checked(base, info['downloads'])
        downloads = {item['day']: item for item in original['downloads']}
        hashes = [info['downloads']['stored_sha256']]
    elif extra and screening.get(package, {}).get('registry', {}).get('path'):
        info = screening[package]
        registry = checked(base, info['registry'])
        reg_hash = info['registry']['stored_sha256']
        downloads, hashes = {}, []
        if info.get('downloads', {}).get('path'):
            original = checked(base, info['downloads'])
            downloads = {item['day']: item for item in original['downloads']}
            hashes = [info['downloads']['stored_sha256']]
    elif extra:
        path = output / 'sources' / (quote(package, safe='') + '.registry.json.gz')
        registry, reg_hash = acquire('https://registry.npmjs.org/' + quote(package, safe=''), path, client)
        downloads, hashes = {}, []
    else:
        raise ValueError('Package outside verified acquisition')
    # Always reuse completed cached downloads, even in offline mode.
    for year in range(start.year, end.year + 1):
        lower = max(start, datetime(year, 1, 1, tzinfo=UTC))
        upper = min(end, datetime(year + 1, 1, 1, tzinfo=UTC)) - DAY
        if lower > upper:
            continue
        span = f'{lower.date()}:{upper.date()}'
        path = output / 'sources' / (quote(package, safe='') + '.' + span.replace(':', '_') + '.downloads.json.gz')
        if not path.exists():
            created = utc(registry['time']['created'])
            first_day = max(lower, created.replace(hour=0, minute=0, second=0, microsecond=0))
            if first_day > upper:
                continue
            if all((first_day + DAY * i).date().isoformat() in downloads for i in range((upper - first_day).days + 1)):
                client.stats['fully_covered_spans_skipped'] += 1
                continue
            if not acquire_downloads or client.blocked:
                client.stats['uncached_spans_not_requested'] += 1
                continue
        try:
            if path.exists():
                obj, digest = read(path), sha(path)
                client.stats['cache_hits'] += 1
            else:
                # Validate before caching; never cache a 429 or invalid payload.
                raw = client.fetch('https://api.npmjs.org/downloads/range/' + span + '/' + quote(package, safe='@/'))
                obj = json.loads(raw)
                validate_downloads(obj, package, lower, upper)
                for day, item in validate_downloads(obj, package, lower, upper).items():
                    if day in downloads and downloads[day] != item:
                        raise ValueError('Conflicting retained and acquired download observations')
                atomic_bytes(path, gzip.compress(raw, mtime=0))
                digest = sha(path)
                client.stats['new_cached_spans'] += 1
            observations = validate_downloads(obj, package, lower, upper)
            for day, item in observations.items():
                if day in downloads and downloads[day] != item:
                    raise ValueError('Conflicting retained and acquired download observations')
            downloads.update(observations)
            hashes.append(digest)
        except (OSError, ValueError, KeyError) as e:
            client.stats['download_span_failures'] += 1
            print(f'Download source unavailable: {package} {span}: {e}', file=sys.stderr, flush=True)
    return registry, reg_hash, list(downloads.values()), ';'.join(hashes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=Path.cwd())
    parser.add_argument('--output', type=Path, default=Path('history/output'))
    parser.add_argument('--start-year', type=int, default=2023)
    parser.add_argument('--advisory-git', type=Path, help='Full local clone of github/advisory-database')
    parser.add_argument('--extra-packages', type=int, default=0, help='Acquire additional frozen candidates, without selecting on labels')
    parser.add_argument('--download-history', action='store_true', help='Request earlier npm download observations')
    parser.add_argument('--request-interval', type=float, default=1.5, help='Minimum seconds between npm requests')
    parser.add_argument('--packages', nargs='+', help='Restrict to these package names for a reproducibility check')
    parser.add_argument('--cutoff', help='Use just this UTC calendar month boundary (YYYY-MM-DD)')
    parser.add_argument('--limit-packages', type=int, default=0, help='Small reproducibility run')
    args = parser.parse_args()
    if not 2017 <= args.start_year <= 2025 or args.extra_packages < 0 or args.limit_packages < 0 or not math.isfinite(args.request_interval) or args.request_interval < 0:
        parser.error('Invalid year or package limit')
    if args.extra_packages and not args.advisory_git:
        parser.error('New packages require a complete advisory Git mirror')
    repo = args.repo.resolve()
    base = repo / 'datasets/training'
    sys.path.insert(0, str(repo / 'src'))
    from pcom01.npm import exact_purl
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    acquisition = read(base / 'data/provenance/acquisition.json')['packages']
    screening = read(base / 'data/provenance/npm-screening.json')['packages']
    decisions = read(base / 'data/corrected/package-decisions.json')
    original_names = set(decisions)
    packages = sorted(original_names)
    if args.extra_packages:
        pool = read(base / 'config/candidates.json')['packages']
        extra = sorted({p['name'] for p in pool} - original_names,
                       key=lambda n: hashlib.sha256(n.encode()).hexdigest())[:args.extra_packages]
        packages += extra
    if args.packages:
        if not set(args.packages) <= set(packages):
            parser.error('--packages must be within the selected cohort')
        packages = sorted(set(args.packages))
    if args.limit_packages:
        packages = packages[:args.limit_packages]
    archives = ArchiveSnapshots(base)
    git = GitSnapshots(args.advisory_git, packages, output / 'snapshot-cache') if args.advisory_git else None
    cutoffs = [datetime(y, m, 1, tzinfo=UTC) for y in range(args.start_year, 2027) for m in (1, 4, 7, 10)
               if datetime(y, m, 1, tzinfo=UTC) <= datetime(2026, 7, 1, tzinfo=UTC)]
    cutoff_max = datetime(2026, 7, 1, tzinfo=UTC)
    if args.cutoff:
        requested = utc(args.cutoff + 'T00:00:00Z')
        if requested not in cutoffs:
            parser.error('--cutoff must be a quarterly boundary in the configured date range')
        cutoffs = [requested]
    client = DownloadClient(interval=args.request_interval)
    failures, evidence, rows = [], [], []
    # Chronological greedy admission avoids overlapping outcome windows within a package.
    for index, package in enumerate(packages, 1):
        if index == 1 or index % 10 == 0 or index == len(packages):
            print(f'[{index}/{len(packages)}] {package}; examples so far: {len(rows)}', file=sys.stderr, flush=True)
        try:
            registry, reg_hash, downloads, dl_hash = package_sources(base, acquisition, screening, package, output,
                 package not in original_names, args.download_history, months_before(cutoffs[0], 12), cutoff_max, client)
            if registry.get('name') != package:
                raise ValueError('Registry package identity mismatch')
            items = releases(registry)
        except (OSError, ValueError, KeyError) as e:
            failures.append({'package': package, 'stage': 'sources', 'reason': str(e)})
            continue
        last_end = datetime.min.replace(tzinfo=UTC)
        last_allowed = utc(decisions[package]['origin']) if package in decisions else cutoff_max + HORIZON
        for cutoff in cutoffs:
            start = months_before(cutoff, 12)
            try:
                anchor = select_anchor(items, start, cutoff)
                if anchor is None:
                    continue
                _, version, t = anchor
                end = t + HORIZON
                if t < last_end or end > last_allowed:
                    continue
                # New packages require the full mirror; retained projections cover only the old cohort.
                def snapshot(at):
                    if package in original_names and archives.resolve(at) is not None:
                        return archives.get(at, package)
                    if git is None:
                        raise ValueError('Historical boundary not available in retained archives')
                    return git.get(at, package)
                history, outcome = snapshot(t), snapshot(end)
                x = get_features(registry, items, anchor, start, cutoff, downloads, history, package)
                y, ids = get_targets(history, outcome, package, t)
                row = dict(zip(META, [package, exact_purl(package, version), iso(t), iso(start), iso(cutoff), iso(end),
                                       history.commit_sha, outcome.commit_sha, reg_hash, dl_hash,
                                       'retained_or_pinned_git']))
                row.update(zip(FEATURES, x)); row.update(zip(TARGETS, y))
                rows.append(row)
                evidence.append({'package': package, 'origin': iso(t), 'outcome_end': iso(end),
                                 'history_commit': history.commit_sha, 'outcome_commit': outcome.commit_sha,
                                 'history_ids': sorted(a.ghsa_id for a in history.advisories.values()
                                     if package in a.packages and a.published < t and a.active_before(t)),
                                 'target_ids': ids})
                last_end = end
            except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as e:
                failures.append({'package': package, 'cutoff': iso(cutoff), 'reason': str(e)})
    csv_path = output / 'historical_examples.csv'
    with csv_path.open('w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=META + FEATURES + TARGETS); w.writeheader(); w.writerows(rows)
    (output / 'evidence.json').write_text(json.dumps(evidence, indent=2) + '\n')
    (output / 'failures.json').write_text(json.dumps(failures, indent=2) + '\n')
    summary = {'examples': len(rows), 'unique_packages': len({r['package'] for r in rows}),
               'positive_examples': sum(any(r[t] for t in TARGETS[:4]) for r in rows),
               'positive_packages': len({r['package'] for r in rows if any(r[t] for t in TARGETS[:4])}),
               'severity_totals': {t: sum(r[t] for r in rows) for t in TARGETS},
               'source_failures_or_unavailable_windows': len(failures),
               'download_acquisition': dict(client.stats),
               'download_network_paused': client.blocked,
               'examples_with_missing_download_features': sum(r['log_downloads_per_day'] is None for r in rows),
               'dataset_sha256': sha(csv_path), 'git_tip': git.tip if git else None,
               'official_csv_unchanged': True,
               'limitations': ['Retrospective npm metadata and downloads; missing observations are not zero.',
                  'GHSA reviewed Git state is an approximation of historical service availability.',
                  'Cohort is retrospective; no outcome-based package selection.',
                  'This is a feature sidecar, not a replacement for the 224-column course schema.']}
    (output / 'manifest.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))
    return 0 if rows else 2


if __name__ == '__main__':
    raise SystemExit(main())
