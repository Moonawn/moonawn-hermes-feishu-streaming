import asyncio
import json
from pathlib import Path
import tempfile
from unittest.mock import patch
import unittest

from moonawn_feishu import __version__
from moonawn_feishu.doctor import diagnose, source_version
from moonawn_feishu.diagnostics import Diagnostics
from moonawn_feishu.hermes_bridge import inspect_hermes
from moonawn_feishu.render import short_elapsed, tool_rows


class DoctorTests(unittest.TestCase):
    def test_catalog_dependency_and_unified_session_contract(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'install-stamp.json').write_text('{"baseVersion":"1.0.2"}')
            with patch('moonawn_feishu.doctor.inspect_hermes', return_value={'checks': []}) as inspect:
                opts = dict(source_only=True, feishu_package=root)
                self.assertFalse(diagnose(root, **opts)['passed'])
                (root / 'plugin.yaml').write_text('name: feishu\nversion: 2.0.1\n')
                (root / '__init__.py').write_text('raise RuntimeError("do not import")')
                (root / 'register.py').touch()
                self.assertTrue(diagnose(root, **opts)['passed'])
                inspect.assert_called_with(root, catalog=True, feishu_package=root)

    def test_validated_host_sdk_pairs_and_unknown_versions(self):
        with tempfile.TemporaryDirectory() as folder, patch(
            'moonawn_feishu.doctor.inspect_hermes', return_value={'checks': []}
        ):
            for version, sdk, host_status, sdk_status in (
                ('0.22.1', '1.7.5', 'pass', 'pass'),
                ('0.23.5', '1.7.5', 'pass', 'pass'),
                ('0.23.5', '1.6.8', 'pass', 'pass'),
                ('0.22.1', '1.6.8', 'pass', 'warn'),
                ('0.23.6', '1.6.8', 'fail', 'warn'),
            ):
                with self.subTest(version=version, sdk=sdk), patch(
                    'moonawn_feishu.doctor.source_version', return_value=version
                ), patch('importlib.metadata.version', return_value=sdk):
                    result = diagnose(Path(folder))
                    statuses = {check['name']: check['status'] for check in result['checks']}
                    self.assertEqual((statuses['hermes_version'], statuses['sdk']), (host_status, sdk_status))

    def test_untrusted_host_source_is_parsed_without_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / 'hermes_cli').mkdir()
            sentinel = root / 'must-not-exist'
            (root / 'hermes_cli/__init__.py').write_text(
                '__version__ = "0.22.1"\nraise RuntimeError("never import")\n')
            self.assertEqual(source_version(root), '0.22.1')
            report = diagnose(root, source_only=True)
            self.assertFalse(report['passed'])
            self.assertFalse(sentinel.exists())
            self.assertNotIn(str(root), json.dumps(report))
            (root / 'install-stamp.json').write_text('{"baseVersion":"0.22.1"}')
            (root / 'hermes_cli/__init__.py').write_text('__version__: str\n')
            self.assertEqual(source_version(root), '0.22.1')

    def test_malformed_host_reports_failure_without_traceback_or_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / 'gateway').mkdir()
            (root / 'gateway/run_turn.py').write_text('not python !!!!')
            self.assertFalse(inspect_hermes(root)['static_surface_passed'])

    def test_stale_health_cannot_prove_active_factory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / 'plugins/moonawn-feishu').mkdir(parents=True)
            (root / 'plugins/moonawn-feishu/plugin.yaml').write_text('name: moonawn-feishu\n')
            (root / 'moonawn-feishu').mkdir()
            health = dict(schema=1, running=True, updated_at=10, adapter_active=True,
                          factory_matches=True, plugin_version=__version__, consumers_observed=1)
            path = root / 'moonawn-feishu/health.json'; path.write_text(json.dumps(health))
            with patch('moonawn_feishu.doctor.source_version', return_value='0.22.1'), patch(
                    'moonawn_feishu.doctor.inspect_hermes', return_value={'checks': []}):
                stale = diagnose(root, root, source_only=True, require_running=True, now=100)
                self.assertFalse(stale['passed'])
                self.assertNotIn('active_factory', [x['name'] for x in stale['checks']])
                fresh = diagnose(root, root, source_only=True, require_running=True, now=11)
                self.assertTrue(fresh['passed'])
                health['factory_matches'] = False; path.write_text(json.dumps(health))
                self.assertFalse(diagnose(root, root, source_only=True, require_running=True, now=11)['passed'])

    def test_unknown_timing_and_redundant_success_are_not_fabricated_details(self):
        self.assertEqual(short_elapsed(None), '耗时未记录')
        self.assertEqual(short_elapsed(float('nan')), '耗时未记录')
        self.assertEqual(short_elapsed(.001), '1ms')
        tools = [{'label': 'read_file', 'state': 'done', 'elapsed': .002, 'outcome': '已完成'}]
        row = tool_rows(tools, True)[0]['content']
        self.assertEqual(row.count('✓'), 1)
        self.assertNotIn('完成', row)
        self.assertIn('2ms', row)
        tools[0]['outcome'] = '核对 3 份文件'
        self.assertIn('核对 3 份文件', tool_rows(tools, True)[0]['content'])


class DiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    async def test_bounded_snapshot_is_marked_stopped_on_close(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'health.json'
            monitor = Diagnostics(path, lambda: {'adapter_active': True}, interval=.001)
            for i in range(140): monitor.record('stop_dispatch', i / 1000)
            await monitor._write_async()
            self.assertTrue(json.loads(path.read_text())['running'])
            monitor.start()
            await monitor.close()
            snapshot = json.loads(path.read_text())
            self.assertFalse(snapshot['running'])
            self.assertEqual(len(snapshot['timings_ms']['stop_dispatch']), 128)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
