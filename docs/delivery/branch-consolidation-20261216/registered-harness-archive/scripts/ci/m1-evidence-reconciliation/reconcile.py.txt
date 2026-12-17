"""Read-only reconciliation of backend-shard reports; never grants M1 certification."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile


def digest(items):
    return hashlib.sha256('\n'.join(sorted(items)).encode()).hexdigest()


def reconcile(reports, commit, tree, count=8):
    exact, foreign, invalid = {}, [], []
    for r in reports:
        if (r.get('checkout'), r.get('tree')) != (commit, tree):
            foreign.append({'checkout': r.get('checkout'), 'tree': r.get('tree'), 'index': r.get('index')})
            continue
        i = r.get('index')
        if type(i) is not int or not 0 <= i < count or r.get('total') != count or i in exact:
            invalid.append(i)
            continue
        exact[i] = r
    assigned = [case for r in exact.values() for case in r['assigned']]
    inventories = {(r['collected'], r['collection_hash']) for r in exact.values()}
    missing = sorted(set(range(count)) - exact.keys())
    skipped = [case for r in exact.values() for case in r['skipped_cases']]
    errors = [case for r in exact.values() for case in r['errors']]
    complete = not missing and not invalid and len(inventories) == 1 and len(assigned) == len(set(assigned)) and bool(assigned) and inventories == {(len(assigned), digest(assigned))}
    valid = all(r['executed'] == len(r['assigned']) and r['skipped'] == len(r['skipped_cases']) and r['exit'] == 0 for r in exact.values())
    passed = bool(complete and valid and not skipped and not errors)
    return {'checkout': commit, 'tree': tree, 'exact_shards': sorted(exact), 'missing_shards': missing,
            'invalid_shards': invalid, 'foreign_shards_reference_only': foreign, 'assigned': len(assigned),
            'executed': sum(r['executed'] for r in exact.values()), 'errors': errors, 'skipped_cases': skipped,
            'inventory_complete': complete, 'backend_gate_passed': passed, 'm1_certified': False}


def read_report(path):
    if path.suffix == '.zip':
        with zipfile.ZipFile(path) as z:
            return json.loads(z.read('backend-shard.json'))
    return json.loads(path.read_text())


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--commit', required=True)
    p.add_argument('--tree', required=True)
    p.add_argument('reports', type=Path, nargs='+')
    a = p.parse_args()
    result = reconcile([read_report(path) for path in a.reports], a.commit, a.tree)
    print(json.dumps(result, indent=2, sort_keys=True))
    raise SystemExit(not result['backend_gate_passed'])
