"""Run incident-linked offline regressions; never promote old/live evidence to a fresh pass."""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import platform
import socket
import subprocess
import sys
import time
import tomllib
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
CATALOG = ROOT / 'tests/fixtures/regression-cases.json'


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def validate(catalog, available):
    if catalog.get('schema') != 1 or not catalog.get('cases'):
        raise ValueError('nonempty schema 1 case catalog required')
    seen = set()
    for case in catalog['cases']:
        if case['id'] in seen:
            raise ValueError('duplicate case: ' + case['id'])
        seen.add(case['id'])
        if not case.get('source') or not case.get('trigger') or not case.get('expected'):
            raise ValueError('case requires provenance, trigger and oracle: ' + case['id'])
        if not isinstance(case.get('tests'), list) or not case.get('required_layers'):
            raise ValueError('case requires test selectors and evidence layers: ' + case['id'])
        if not case['tests'] and not case.get('gap'):
            raise ValueError('untested case must explain its gap: ' + case['id'])
        missing = set(case['tests']) - available
        if missing:
            raise ValueError('missing tests in ' + case['id'] + ': ' + ', '.join(sorted(missing)))


class EvidenceResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.outcomes, self.started = {}, {}

    def startTest(self, test):
        super().startTest(test)
        self.started[test.id()] = time.perf_counter()

    def mark(self, test, status):
        self.outcomes[test.id()] = {'status': status}

    def addSuccess(self, test):
        super().addSuccess(test)
        self.outcomes.setdefault(test.id(), {'status': 'passed'})

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.mark(test, 'failed')

    def addError(self, test, err):
        super().addError(test, err)
        self.mark(test, 'error')

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.mark(test, 'skipped')

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self.mark(test, 'expected_failure')

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self.mark(test, 'unexpected_success')

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            self.mark(test, 'failed')

    def stopTest(self, test):
        item = self.outcomes.setdefault(test.id(), {'status': 'not_completed'})
        item['duration_ms'] = round((time.perf_counter() - self.started[test.id()]) * 1000, 2)
        super().stopTest(test)


def assess(case, outcomes):
    statuses = [outcomes.get(test, {}).get('status', 'not_run') for test in case['tests']]
    offline = ('not_covered' if not statuses else 'passed' if all(s == 'passed' for s in statuses)
               else 'failed' if any(s in {'failed', 'error', 'unexpected_success'} for s in statuses)
               else 'incomplete')
    if offline == 'passed' and case.get('offline_coverage') == 'partial':
        offline = 'partial'
    # This command supplies only freshly executed offline evidence. Historical
    # acceptance is contextual provenance, never a pass on the current tree.
    pending = [layer for layer in case['required_layers'] if layer != 'offline']
    if offline != 'passed' and 'offline' in case['required_layers']:
        pending.insert(0, 'offline')
    return {**case, 'offline_result': offline, 'pending_layers': pending,
            'acceptance_complete': offline == 'passed' and not pending}


def source_fingerprint(root=ROOT):
    paths = sorted(set(root.glob('src/**/*.py')) | set(root.glob('tests/**/*.py'))
                   | set((root / 'src/moonawn_feishu/art').glob('galaxy.*'))
                   | set(root.glob('tests/fixtures/*.json')) | set(root.glob('docs/*.json'))
                   | {root / p for p in ('pyproject.toml', 'plugin.yaml', 'scripts/verify_regressions.py',
                                         'scripts/verify.py', 'scripts/doctor.py', 'scripts/host_smoke.py')})
    digest = hashlib.sha256()
    for path in paths:
        data = path.read_bytes()
        name = path.relative_to(root).as_posix().encode()
        digest.update(len(name).to_bytes(8, 'big') + name)
        digest.update(len(data).to_bytes(8, 'big') + data)
    return digest.hexdigest()


def markdown(report):
    summary = report['summary']
    lines = ['# 流式事故回归报告', '',
             f"生成时间：{report['created_at']}。源码指纹：`{report['source_sha256']}`。", '',
             f"测试 {summary['tests_run']} 项；失败/错误 {summary['tests_failed']} 项；未通过或跳过 {summary['tests_incomplete']} 项。",
             f"场景 {summary['cases']} 项；离线通过 {summary['offline_passed']} 项；部分覆盖 {summary['offline_partial']} 项；离线缺失 {summary['offline_not_covered']} 项。", '',
             '**本次仅提供离线证据。旧版本实网记录不会自动证明当前源码已通过实网验收。**', '',
             '| 场景 | 来源类型 | 离线结果 | 尚需本版本证据 |', '|---|---|---|---|']
    for case in report['cases']:
        lines.append(f"| {case['id']} {case['title']} | {case['basis']} | {case['offline_result']} | {', '.join(case['pending_layers']) or '—'} |")
    lines.extend(['', '## 未覆盖说明', ''])
    for case in report['cases']:
        if case.get('gap'):
            lines.append(f"- {case['id']}：{case['gap']}")
    lines.extend(['', '本地测试耗时不代表模型、飞书或网络延迟。完整测试 ID、输入与验收标准见同目录 JSON。', ''])
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'artifacts/regressions')
    parser.add_argument('--strict-acceptance', action='store_true',
                        help='Return 2 while any required acceptance layer is unverified; never deploys')
    args = parser.parse_args()
    catalog = json.loads(CATALOG.read_text())
    try:
        before = source_fingerprint()
        with ExitStack() as stack:
            for target, name in ((socket.socket, 'connect'), (socket.socket, 'connect_ex'),
                                 (socket.socket, 'sendto'), (socket, 'create_connection'), (socket, 'getaddrinfo')):
                stack.enter_context(patch.object(target, name, side_effect=AssertionError('offline suite prohibits network')))
            suite = unittest.defaultTestLoader.discover(str(ROOT / 'tests'))
            available = {test.id() for test in flatten(suite)}
            if unittest.defaultTestLoader.errors:
                raise ValueError('test discovery failed')
            validate(catalog, available)
            result = unittest.TextTestRunner(verbosity=1, resultclass=EvidenceResult).run(suite)
            spec = importlib.util.spec_from_file_location('synthetic_checks', ROOT / 'scripts/verify.py')
            synthetic = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(synthetic)
            benchmark = asyncio.run(synthetic.benchmark())
            paced = asyncio.run(synthetic.paced_simulation())
        unchanged = before == source_fingerprint()
        cases = [assess(case, result.outcomes) for case in catalog['cases']]
    except (ValueError, KeyError, TypeError) as error:
        print('Invalid regression evidence: ' + str(error), file=sys.stderr)
        return 1
    counts = Counter(item['offline_result'] for item in cases)
    test_counts = Counter(item['status'] for item in result.outcomes.values())
    incomplete = sum(n for s, n in test_counts.items() if s not in {'passed', 'failed', 'error', 'unexpected_success'})
    offline_passed = result.wasSuccessful() and not incomplete and unchanged
    blockers = [case['id'] for case in cases if case['acceptance_required'] and not case['acceptance_complete']]
    try:
        base_commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, stderr=subprocess.DEVNULL).decode().strip()
    except (OSError, subprocess.CalledProcessError):
        base_commit = None
    report = {'schema': 1, 'created_at': datetime.now(timezone.utc).isoformat(),
              'plugin_version': tomllib.loads((ROOT / 'pyproject.toml').read_text())['project']['version'],
              'python': platform.python_version(), 'base_commit': base_commit, 'source_sha256': before,
              'source_unchanged_during_run': unchanged, 'fresh_evidence_layers': ['offline'],
              'network': 'blocked_in_process', 'live_delivery_attempted': False,
              'offline_passed': offline_passed, 'full_acceptance_ready': offline_passed and not blockers,
              'acceptance_blockers': blockers,
              'synthetic_benchmark': benchmark, 'paced_simulation': paced,
              'summary': {'tests_run': result.testsRun, 'tests_passed': test_counts['passed'],
                          'tests_failed': len(result.failures) + len(result.errors) + len(result.unexpectedSuccesses),
                          'tests_incomplete': incomplete, 'cases': len(cases),
                          'offline_passed': counts['passed'], 'offline_failed': counts['failed'],
                          'offline_partial': counts['partial'],
                          'offline_not_covered': counts['not_covered'], 'offline_incomplete': counts['incomplete']},
              'cases': cases, 'tests': result.outcomes}
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    (args.output_dir / 'report.md').write_text(markdown(report))
    print(json.dumps({'summary': report['summary'], 'offline_passed': offline_passed,
                      'full_acceptance_ready': report['full_acceptance_ready'],
                      'source_sha256': before}, ensure_ascii=False, indent=2))
    if not offline_passed:
        return 1
    return 2 if args.strict_acceptance and blockers else 0


if __name__ == '__main__':
    raise SystemExit(main())
