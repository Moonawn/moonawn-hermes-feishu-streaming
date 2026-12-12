"""A regression report must fail closed rather than overstate its evidence."""
import importlib.util
import io
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('incident_report', Path(__file__).resolve().parents[1] / 'scripts/verify_regressions.py')
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)


class RegressionEvidenceTests(unittest.TestCase):
    def case(self, **changes):
        return dict(id='demo', source='synthetic', trigger='replay', expected=['exact result'],
                    tests=['test_demo.Contract.test_result'], required_layers=['offline', 'feishu_web'],
                    historical_evidence='previous version passed', **changes)

    def test_missing_selector_is_error_not_empty_green_suite(self):
        with self.assertRaisesRegex(ValueError, 'missing tests'):
            report.validate({'schema': 1, 'cases': [self.case()]}, set())

    def test_old_live_record_does_not_certify_current_source(self):
        case = self.case()
        result = report.assess(case, {case['tests'][0]: {'status': 'passed'}})
        self.assertEqual(result['offline_result'], 'passed')
        self.assertEqual(result['pending_layers'], ['feishu_web'])
        self.assertFalse(result['acceptance_complete'])

    def test_skip_expected_failure_and_missing_are_not_passes(self):
        case = self.case()
        for status in ('skipped', 'expected_failure', 'not_run'):
            with self.subTest(status=status):
                result = report.assess(case, {case['tests'][0]: {'status': status}})
                self.assertEqual(result['offline_result'], 'incomplete')
                self.assertFalse(result['acceptance_complete'])

    def test_partial_mapping_does_not_certify_whole_incident(self):
        case = self.case(offline_coverage='partial')
        result = report.assess(case, {case['tests'][0]: {'status': 'passed'}})
        self.assertEqual(result['offline_result'], 'partial')
        self.assertIn('offline', result['pending_layers'])

    def test_failed_subtest_is_reported_on_parent_case(self):
        class DeliberateFailure(unittest.TestCase):
            def test_sample(self):
                with self.subTest(sample='wrong-body'):
                    self.assertEqual('wrong', 'expected')
        stream = unittest.runner._WritelnDecorator(io.StringIO())
        result = report.EvidenceResult(stream, True, 0)
        test = DeliberateFailure('test_sample')
        test.run(result)
        self.assertEqual(result.outcomes[test.id()]['status'], 'failed')
