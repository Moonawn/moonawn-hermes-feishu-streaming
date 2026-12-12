"""Native starflow view and synthetic timing boundaries."""
import json
import unittest
from types import SimpleNamespace

from moonawn_feishu.model import Identity, Phase, Route, digest
from moonawn_feishu.render import render, body_text
from moonawn_feishu.telemetry import TurnTelemetry, metric_lines


class StarflowTests(unittest.TestCase):
    def phase(self, **kwargs):
        return Phase(Identity(Route('demo', 'bot', 'demo', 'private', 'topic'), 'turn'),
                     header={'style': 'starflow', 'png': 'still', 'gif': 'live', 'title': '青杉'}, **kwargs)

    def test_wait_output_span_and_no_session_id_in_card(self):
        now = [10.0]
        meter = TurnTelemetry(clock=lambda: now[0])
        agent = SimpleNamespace(session_id='private-session-for-test', model='demo')
        meter.attach(agent)
        now[0] = 13.2
        meter.note_content()
        now[0] = 16
        meter.note_content()
        now[0] = 18
        data = meter.finish(success=True)
        now[0] = 19
        self.assertEqual(meter.snapshot(), data)
        self.assertEqual((data['first_body_s'], data['output_span_s']), (3.2, 4.8))
        card = render(self.phase(metrics=data, body='原始答案', terminal='final'))
        text = json.dumps(card, ensure_ascii=False)
        self.assertIn('#'+digest(agent.session_id)[:6].upper(), text)
        self.assertNotIn(agent.session_id, text)
        self.assertIn('等首段 3.2s', text)
        self.assertIn('产出 4.8s', text)
        self.assertEqual(body_text(card), '原始答案')
        self.assertEqual(card['body']['elements'][0]['columns'][1]['elements'][0]['img_key'], 'still')

    def test_unreported_wait_and_cache_are_not_fabricated(self):
        data = TurnTelemetry().finish()
        self.assertNotIn('first_body_s', data)
        self.assertIn('命中 —', metric_lines(data, starflow=True)[0])
        data['usage'] = {'input': 4, 'output': 1, 'cache_read': 0}
        self.assertIn('命中 0%', metric_lines(data, starflow=True)[0])
        self.assertNotIn('等首段', json.dumps(render(self.phase(metrics=data)), ensure_ascii=False))

    def test_suppress_duplicate_progress_keep_failure_and_hide_success(self):
        phase = self.phase(body='已输出', tools={'a': dict(label='read_file', state='done',
                           preview='record', iteration=1, elapsed=.2)})
        card = render(phase, ripple_key='unused')
        elements = card['body']['elements']
        self.assertNotIn('background_style', elements[0])
        self.assertNotIn('stream_state', [e.get('element_id') for e in elements])
        self.assertEqual(elements[-1]['elements'][0]['element_id'], 'usage_summary')
        def expanded():
            rows = render(phase)['body']['elements'][-1]['elements']
            return next(r['expanded'] for r in rows if r.get('element_id') == 'loop_1')
        self.assertFalse(expanded())
        phase.tools['a']['state'] = 'failed'
        self.assertTrue(expanded())

    def test_no_untrusted_identifier_rendered(self):
        card = render(self.phase(metrics={'session_tag': 'raw-private-value'}))
        self.assertNotIn('raw-private-value', json.dumps(card))
