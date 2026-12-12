"""Cache accounting and native request facts stay distinct from turn totals."""
import json
import re
from types import SimpleNamespace as NS
import unittest

from moonawn_feishu.model import Identity, Phase, Route
from moonawn_feishu.render import render, body_text
from moonawn_feishu.telemetry import TurnTelemetry, cache_hit, metric_lines


class UsageDisplayTests(unittest.TestCase):
    def agent(self):
        return NS(model='fixture-model', provider='fixture', session_prompt_tokens=10000,
                  session_completion_tokens=1000, session_cache_read_tokens=8000,
                  session_cache_write_tokens=200, session_reasoning_tokens=100,
                  session_api_calls=8, _last_turn_usage={'prompt_tokens': 9000},
                  context_compressor=NS(context_length=32000), reasoning_config={'effort': 'high'})

    def turn(self):
        agent = self.agent()
        meter = TurnTelemetry(clock=lambda: 20)
        meter.attach(agent)
        agent.session_prompt_tokens += 1000
        agent.session_completion_tokens += 200
        agent.session_cache_read_tokens += 700
        agent.session_cache_write_tokens += 100
        agent.session_reasoning_tokens += 20
        agent.session_api_calls += 2
        agent._last_turn_usage = {'prompt_tokens': 12000}
        return meter, agent

    def test_turn_cache_ratio_and_total_never_double_count_subsets(self):
        meter, _ = self.turn()
        metrics = meter.snapshot()
        self.assertEqual(cache_hit(metrics['usage']), '70.00%')
        self.assertIn('Token 1,200', metric_lines(metrics)[0])
        p = Phase(Identity(Route('a', 'b', 'p', 'c'), 'turn'), body='原文')
        p.metrics = metrics
        card = render(p)
        text = json.dumps(card, ensure_ascii=False)
        self.assertEqual(body_text(card), '原文')
        plain = re.sub(r'<[^>]+>', '', text).replace('**', '')
        self.assertIn('缓存  读取 700', plain)
        self.assertIn('输出 200', text)
        self.assertIn('非缓存输入 200', text)
        self.assertIn('输入 1,000', text)
        self.assertIn('创建 100', text)
        self.assertIn('含推理 20', text)
        self.assertEqual(text.count('fixture-model'), 1)

    def test_unknown_zero_zero_denominator_and_invalid_cache_are_distinct(self):
        for usage in (None, {'input': 200}, {'input': 0, 'cache_read': 0},
                      {'input': 200, 'cache_read': 201}, {'input': 200, 'cache_read': -1}):
            with self.subTest(usage=usage):
                self.assertIsNone(cache_hit(usage))
        self.assertIn('Token —', metric_lines({'usage': {'input': 200}}, compact=True)[0])
        self.assertEqual(cache_hit({'input': 200, 'cache_read': 0}), '0.00%')
        self.assertEqual(cache_hit({'input': 100000, 'cache_read': 99950}), '99.95%')
        agent = NS(model='fixture', session_prompt_tokens=0, session_completion_tokens=0)
        meter = TurnTelemetry(); meter.attach(agent)
        agent._last_turn_usage = {'prompt_tokens': 100}
        agent.session_prompt_tokens = 100
        self.assertNotIn('cache_read', meter.snapshot()['usage'])
        self.assertIsNone(meter.snapshot()['api_calls'])
        self.assertIn('缓存 —', metric_lines(meter.snapshot())[0])

    def test_request_context_is_not_cumulative_usage_or_previous_turn(self):
        agent = self.agent(); meter = TurnTelemetry(); meter.attach(agent)
        self.assertIsNone(meter.snapshot()['request_context'])
        agent._last_turn_usage = {'prompt_tokens': 12000}
        agent.session_prompt_tokens += 30000
        metrics = meter.snapshot()
        self.assertEqual(metrics['request_context'], {'input': 12000, 'limit': 32000})
        self.assertEqual(metrics['usage']['input'], 30000)
        self.assertEqual(metrics['reasoning_effort'], 'high')
        agent.reasoning_config = {'effort': 'https://private.invalid/secret'}
        self.assertIsNone(meter.snapshot()['reasoning_effort'])

    def test_expansion_exposes_statistics_and_call_summary_without_second_click(self):
        meter, _ = self.turn()
        p = Phase(Identity(Route('a', 'b', 'p', 'c'), 'turn'), body='完整答案')
        p.metrics = {**meter.snapshot(), 'iteration': 1}
        p.tools = {'tool': {'label': 'terminal', 'state': 'done', 'iteration': 1,
                            'preview': '核对给定样本', 'elapsed': .047}}
        panel = render(p)['body']['elements'][-1]
        self.assertFalse(panel['expanded'])
        facts = next(row for row in panel['elements'] if row.get('element_id') == 'usage_summary')
        self.assertEqual(facts['tag'], 'markdown')
        self.assertIn('输入 1,000 · 输出 200 · 含推理 20', facts['content'])
        self.assertIn('读取 700 · 非缓存输入 200 · 创建 100', facts['content'])
        self.assertIn('最近输入 12,000 / 32,000', facts['content'])
        loop = next(row for row in panel['elements'] if row.get('element_id') == 'loop_1')
        self.assertTrue(loop['expanded'])
        self.assertIn('核对给定样本', json.dumps(loop, ensure_ascii=False))
        self.assertLess(panel['elements'].index(loop), panel['elements'].index(facts))
        self.assertNotIn('background_style', json.dumps(loop))
        self.assertIn('Think', loop['header']['title']['content'])

    def test_completed_stats_freeze_usage_context_and_effort(self):
        meter, agent = self.turn()
        frozen = meter.finish()
        agent.session_cache_read_tokens += 1000
        agent._last_turn_usage = {'prompt_tokens': 22000}
        agent.reasoning_config = {'effort': 'low'}
        self.assertEqual(meter.snapshot(), frozen)

    def test_reported_call_counts_stay_visible_even_when_rounds_match(self):
        p = Phase(Identity(Route('a', 'b', 'p', 'c'), 'turn'), body='答复', terminal='final')
        p.metrics = {'iteration': 3, 'api_calls': 3, 'tools_started': 2, 'tools_done': 2,
                     'timeline': [{'iteration': 1, 'tools_started': 1}, {'iteration': 2, 'tools_started': 1}],
                     'eta': {'state': 'finished', 'samples': 22}}
        text = json.dumps(render(p), ensure_ascii=False)
        self.assertIn('API 3 次 · 工具回传 2/2', text)
        self.assertNotIn('耗时参考', text)
        for changes in ({'api_calls': 4}, {'tools_done': 1},
                        {'timeline': [{'iteration': 1, 'tools_started': 2}]}):
            with self.subTest(changes=changes):
                prior = dict(p.metrics)
                p.metrics.update(changes)
                self.assertIn(f"API {p.metrics['api_calls']} 次 · 工具回传 {p.metrics['tools_done']}/2", json.dumps(render(p), ensure_ascii=False))
                p.metrics = prior
