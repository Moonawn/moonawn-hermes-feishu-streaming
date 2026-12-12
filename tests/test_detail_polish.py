"""Narrow cards retain facts; diagnostic I/O never becomes a delivery owner."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from moonawn_feishu.diagnostics import Diagnostics
from moonawn_feishu.controls import panel_card
from moonawn_feishu.feishu_transport import LarkSDKWire
from moonawn_feishu.model import Identity, Phase, Route
from moonawn_feishu.render import CARD_BYTES, body_text, render, tool_rows
from moonawn_feishu.store import Store


class DetailPolishTests(unittest.TestCase):
    def phase(self, thread=""):
        p = Phase(Identity(Route('tenant', 'bot', 'profile', 'chat', thread, 'anchor'), 'run'), body='**完整正文**')
        p.metrics = {'iteration': 4, 'elapsed': 99, 'model': 'deepseek-flash',
                     'usage': {'input': 19005, 'output': 1521}, 'output_rate': 15.2,
                     'rate_basis': 'turn_elapsed'}
        return p

    def test_borderline_report_keeps_exact_body_and_usage_in_original_card(self):
        phase = self.phase()
        phase.terminal = "final"
        phase.body = "# Report\n\n" + "A" * 150
        phase.tools = {f"call-{i}": {"iteration": i + 1, "label": "read_file",
                                     "state": "failed" if i == 2 else "done",
                                     "preview": f"Reading section {i + 1}"}
                       for i in range(4)}
        phase.tool_count = len(phase.tools)
        phase.metrics["timeline"] = [{"iteration": i + 1, "tools_started": 1, "tools_done": 1}
                                     for i in range(4)]
        def size(card):
            return len(json.dumps(card, ensure_ascii=False).encode())
        room = CARD_BYTES - size(render(phase))
        phase.body += "A" * (room + 500)
        with patch("moonawn_feishu.render.CARD_BYTES", CARD_BYTES * 2):
            self.assertGreater(size(render(phase)), CARD_BYTES)
        card = render(phase)
        self.assertLessEqual(size(card), CARD_BYTES)
        self.assertEqual(body_text(card), phase.body)
        footer = card["body"]["elements"][-1]
        self.assertIn("Agentloop 4", footer["header"]["title"]["content"])
        self.assertIn("失败", json.dumps(footer, ensure_ascii=False))
        self.assertIn("长文优先", footer["elements"][0]["content"])
        self.assertIn("19,005", next(row["content"] for row in footer["elements"] if row.get("element_id") == "usage_summary"))

    def test_thread_footer_is_shorter_without_rounding_counts_or_changing_answer(self):
        main, topic = render(self.phase()), render(self.phase('thread'))
        full = main['body']['elements'][-1]['header']['title']['content']
        compact = topic['body']['elements'][-1]['header']['title']['content']
        for fact in ('Agentloop 4', 'deepseek-flash', '20,526', '15.2 tok/s'):
            self.assertIn(fact, compact)
        self.assertIn('1m39s', compact)
        self.assertIn('deepseek-flash\nToken 20,526', compact)
        self.assertNotIn('\n', full)
        self.assertLess(len(compact), len(full))
        self.assertEqual(body_text(main), body_text(topic))
        usage = json.dumps(topic['body']['elements'][-1]['elements'], ensure_ascii=False)
        self.assertNotIn('不含入站排队与投递确认', usage)
        help_card = panel_card([], '', {'topic':'t', 'new':'n', 'refresh':'r', 'typing':'y'})
        help_text = json.dumps(help_card, ensure_ascii=False)
        self.assertIn('不含入站排队与投递确认', help_text)
        self.assertIn('不等于模型解码速率', help_text)
        self.assertIn('不是纯思考计时', help_text)

    def test_missing_usage_in_narrow_footer_is_not_zero(self):
        p = self.phase('thread'); p.metrics = {}
        content = render(p)['body']['elements'][-1]['header']['title']['content']
        self.assertIn('Token —', content)
        self.assertIn('模型 —', content)
        self.assertNotIn('Token 0', content)
        self.assertNotIn('0.0', content)

    def test_single_call_without_new_facts_has_no_empty_disclosure(self):
        p = self.phase()
        p.tools = {'call': {'label': 'terminal', 'state': 'done', 'iteration': 4, 'action': 'Running', 'outcome': '已完成'}}
        rows = render(p)['body']['elements'][-1]['elements']
        self.assertFalse(any(row.get('element_id') == 'loop_4' for row in rows))
        self.assertIn('terminal', json.dumps(rows))
        self.assertNotIn('此调用没有', json.dumps(rows, ensure_ascii=False))

    def test_group_with_partial_timing_never_claims_a_complete_total(self):
        tools = [{'label': 'read_file', 'state': 'done', 'preview': '同一公开摘要', 'elapsed': 1.5},
                 {'label': 'read_file', 'state': 'done', 'preview': '同一公开摘要'}]
        row = tool_rows(tools, True)[0]['content']
        self.assertIn('×2', row)
        self.assertIn('已知 1.5s（1/2 次有计时）', row)
        self.assertNotIn('累计', row)

    def test_store_observer_failure_does_not_change_commit_or_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / 'delivery.db')
            def broken(*args): raise RuntimeError('diagnostic sink unavailable')
            store.observe = broken
            store.save_operation('test', {'state': 'done'})
            store.save_operations({'batch': {'state': 'done'}})
            store.save(self.phase())
            self.assertEqual(store.operation('test'), {'state': 'done'})
            self.assertEqual(store.operation('batch'), {'state': 'done'})
            self.assertEqual(len(store.all()), 1)
            store.close()

    def test_stage_samples_are_bounded_thread_safe_and_numeric(self):
        monitor = Diagnostics(Path('unused'), lambda: {})
        def record_batch(_):
            for n in range(200): monitor.record('sdk_request', n / 1000)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(record_batch, range(4)))
        d = monitor.snapshot()
        self.assertEqual(d['stage_counts']['sdk_request'], 800)
        self.assertEqual(d['stage_max_ms']['sdk_request'], 199)
        self.assertEqual(len(d['timings_ms']['sdk_request']), 128)
        with self.assertRaises(ValueError): monitor.record('sdk_request', float('nan'))
        with self.assertRaises(ValueError): monitor.record('arbitrary-label', .1)


class DetailAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_slow_health_write_runs_off_loop_and_close_is_ordered(self):
        with tempfile.TemporaryDirectory() as tmp:
            main_thread = threading.get_ident()
            release = threading.Event()
            entered = asyncio.Event()
            loop = asyncio.get_running_loop()
            path = Path(tmp) / 'health.json'
            seen, fact_threads = [], []
            def facts():
                fact_threads.append(threading.get_ident())
                return {'active_phases': 0}
            monitor = Diagnostics(path, facts)
            original = monitor._write_snapshot
            def delayed(data):
                self.assertNotEqual(threading.get_ident(), main_thread)
                if data['running']:
                    loop.call_soon_threadsafe(entered.set)
                    if not release.wait(2): raise AssertionError('event loop did not release writer')
                seen.append(data['running'])
                original(data)
            monitor._write_snapshot = delayed
            monitor.start()
            try:
                await asyncio.wait_for(entered.wait(), 1)
                closing = asyncio.create_task(monitor.close())
                await asyncio.sleep(0)
                self.assertFalse(closing.done())
                release.set()
                await asyncio.wait_for(closing, 1)
                self.assertEqual(seen, [True, False])
                self.assertEqual(set(fact_threads), {main_thread})
                self.assertFalse(json.loads(path.read_text())['running'])
            finally:
                release.set()
                if not monitor.task.done(): await monitor.close()

    async def test_sdk_queue_request_and_roundtrip_are_separate(self):
        now, records = [10.0], []
        async def blocking(fn):
            now[0] += 2
            return fn()
        def request(value):
            now[0] += 3
            return value
        wire = LarkSDKWire(None, blocking)
        wire.observe = lambda stage, seconds: records.append((stage, seconds))
        with patch('time.perf_counter', lambda: now[0]):
            self.assertEqual(await wire._call(request, 'receipt'), 'receipt')
        self.assertEqual(dict(records), {'sdk_queue': 2, 'sdk_request': 3, 'sdk_roundtrip': 5})

    async def test_sdk_observer_cannot_replace_result_or_native_exception(self):
        async def blocking(fn): return fn()
        wire = LarkSDKWire(None, blocking)
        def broken(*args): raise RuntimeError('diagnostic sink unavailable')
        wire.observe = broken
        self.assertEqual(await wire._call(lambda request: request, 'receipt'), 'receipt')
        def native_error(request): raise LookupError('native failure')
        with self.assertRaisesRegex(LookupError, 'native failure'):
            await wire._call(native_error, None)
