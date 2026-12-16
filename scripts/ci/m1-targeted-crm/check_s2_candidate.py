#!/usr/bin/env python3
"""Fail closed before provisioning the disposable signed-in S2 stack.

Static carrier compatibility only; a pass is NOT acceptance. No imports of
product code, credentials, providers, or database access.
"""
import argparse
import ast
import json
import re
from pathlib import Path
import subprocess

MODULES = {
    'nexus_goal_policy_entry_candidate': {'PendingReviewRoute', 'compose_goal_review'},
    'nexus_policy_default_attest_candidate': {'attest_default_review'},
    'nexus_policy_default_provenance': {'observe_policy_default'},
    'nexus_policy_default_shortlist': {'resolve_policy_default_review'},
    'objective_review_shortlist': {'build_policy_default_shortlist'},
    'objective_qualification_scope': {'allows_verified_reuse', 'planning_read_context'},
    'nexus_scoped_llm_reader': {'LLMReadScope', 'read_scoped_llm_choice'},
    'decision_intelligence_service': {'ScopedRecommendationOption', '_ScopedRecommendationAnswer'},
}
SETTINGS = {'objective_verified_reuse_qualification_enabled',
            'objective_verified_reuse_qualification_org_id',
            'objective_verified_reuse_qualification_environment_id',
            'objective_initial_continuation_enabled'}
SQL = {
    'read_nexus_scoped_llm_state': '20261215031000_nexus_exact_scope_state_reader.sql',
    'attest_nexus_policy_default': '20261215182000_nexus_policy_default_receipt_lineage.sql',
}


def declared(tree):
    return {node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}


def inspect(root):
    missing = []
    for module, symbols in sorted(MODULES.items()):
        path = root / 'backend/app/services' / (module + '.py')
        if not path.is_file():
            missing.append('module:' + module)
            continue
        try:
            available = declared(ast.parse(path.read_text()))
        except (SyntaxError, UnicodeError):
            missing.append('invalid_module:' + module)
            continue
        missing.extend('symbol:' + module + '.' + sym for sym in sorted(symbols - available))
    path = root / 'backend/app/config.py'
    try:
        tree = ast.parse(path.read_text())
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Settings')
        attrs = {n.target.id: n.value for n in cls.body if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)}
        missing.extend('setting:' + sym for sym in sorted(SETTINGS - attrs.keys()))
        for name in sorted(SETTINGS & attrs.keys()):
            default = False if name.endswith('_enabled') else None
            if not isinstance(attrs[name], ast.Constant) or attrs[name].value is not default:
                missing.append('unsafe_default:' + name)
    except (OSError, SyntaxError, UnicodeError, StopIteration):
        missing.append('invalid_settings_contract')
    migrations = sorted((root / 'supabase/migrations').glob('*.sql'))
    for rpc, original in sorted(SQL.items()):
        declaration = re.compile(r'CREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+public\.' + re.escape(rpc) + r'\s*\(', re.I)
        if not any(declaration.search(path.read_text()) for path in migrations):
            missing.append('rpc:' + rpc + ':previous_migration=' + original)
    return missing


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], text=True).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--tree', required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if git(args.candidate, 'rev-parse', 'HEAD') != args.commit or git(args.candidate, 'rev-parse', 'HEAD^{tree}') != args.tree:
        raise SystemExit('Candidate identity mismatch')
    missing = inspect(args.candidate)
    result = {'candidate': args.commit, 'tree': args.tree, 'phase': 'carrier_static_preflight',
              'missing_contracts': missing, 'compatible': not missing, 'm1_certified': False}
    args.out.write_text(json.dumps(result, sort_keys=True) + '\n')
    print(json.dumps(result, sort_keys=True))
    return int(bool(missing))


if __name__ == '__main__':
    raise SystemExit(main())
