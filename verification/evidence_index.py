#!/usr/bin/env python3
"""Reject missing, failing or stale local verification evidence.

This checks report provenance, not the validity of the tests themselves, and
does not imply physical sign-off. Physical CI artifacts are reviewed separately.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = [
    'build/verification/report-all.json',
    'build/differential/report.json',
    'build/formal/report.json',
    'build/formal-control/report.json',
    'build/mutations/report.json',
]

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def inspect(name):
    path = ROOT / name
    result = {'report': name, 'status': 'FAIL', 'errors': []}
    if not path.is_file():
        result['errors'].append('Missing report')
        return result
    result['report_sha256'] = sha(path)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (ValueError, OSError) as exc:
        result['errors'].append(str(exc))
        return result
    result['evidence_level'] = data.get('evidence_level')
    if data.get('status') != 'PASS':
        result['errors'].append('Report status is not PASS')
    hashes = dict(data.get('sources_sha256', {}))
    hashes.update(data.get('programs_sha256', {}))
    if not hashes:
        result['errors'].append('Report has no source hashes')
    if 'runner_sha256' in data:
        runner = 'verification/mutate.py' if '/mutations/' in name else 'verification/run.py'
        hashes[runner] = data['runner_sha256']
    for source, expected in sorted(hashes.items()):
        source = source.replace('\\', '/')
        target = (ROOT / source).resolve()
        if not target.is_relative_to(ROOT.resolve()):
            result['errors'].append(f'Out-of-tree source: {source}')
        elif not target.is_file():
            result['errors'].append(f'Missing source: {source}')
        elif sha(target) != expected:
            result['errors'].append(f'Stale source: {source}')
    result['hashed_inputs_checked'] = len(hashes)
    if not result['errors']:
        result['status'] = 'PASS'
    return result

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reports', nargs='+', default=DEFAULT)
    parser.add_argument('--output', type=Path, default=ROOT/'build/evidence-index.json')
    args = parser.parse_args()
    results = [inspect(name) for name in args.reports]
    report = {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'scope': 'Local verification report status and input-hash freshness only; no physical sign-off.',
        'status': 'PASS' if all(r['status']=='PASS' for r in results) else 'FAIL',
        'reports': results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    for result in results:
        print(result['status'], result['report'])
        for error in result['errors']:
            print('  '+error)
    return 0 if report['status']=='PASS' else 1

if __name__ == '__main__':
    sys.exit(main())
