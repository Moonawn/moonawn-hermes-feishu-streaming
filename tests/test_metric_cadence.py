"""Quiet timers must save work without delaying actual host events or finality."""
from collections import Counter
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS
import socket
import tempfile
import unittest
from unittest.mock import patch

from moonawn_feishu.engine import Engine
from moonawn_feishu.fake_lark import FakeLark
from moonawn_feishu.model import Route
from moonawn_feishu.plugin import Dispatch, ManagedConsumer, _dispatch
from moonawn_feishu.runtime import Runtime, Scope
from moonawn_feishu.store import Store


class CadenceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / 'test.db')
        self.writes = Counter()
        self.store.observe = lambda name, elapsed, **kw: self.writes.update([name])
        self.fake = FakeLark()
        self.runtime = Runtime(Engine(self.store, self.fake), interval=.001)
        self.adapter = NS(_moonawn=self.runtime)
        self.now = 1000.0
        self.consumers = []
        module = ModuleType('gateway.run')
        module._strip_response_attachments_for_direct_send = lambda text, adapter: text
        self.modules = patch.dict('sys.modules', {'gateway.run': module})
        self.modules.start()
        self.network = patch.object(socket.socket, 'connect', side_effect=AssertionError('network forbidden'))
        self.network.start()

    async def asyncTearDown(self):
        for consumer in self.consumers:
            consumer.restore_callbacks()
        await self.runtime.close()
        self.network.stop()
        self.modules.stop()
        self.store.close()
        self.tmp.cleanup()

    def consumer(self, topic='a'):
        scope = Scope(Route('tenant', 'bot', 'profile', 'chat', topic), topic, 'inbound-' + topic)
        token = _dispatch.set(Dispatch(self.adapter, scope))
        try:
            consumer = ManagedConsumer(self.adapter, 'chat')
        finally:
            _dispatch.reset(token)
        consumer._metrics_clock = lambda: self.now
        consumer.telemetry.clock = lambda: self.now
        consumer.telemetry.started = self.now
        agent = NS(model='fixture-model', provider='fixture', session_prompt_tokens=0,
                   session_completion_tokens=0, session_api_calls=0, _last_turn_usage=None)
        consumer.observe_agent(agent)
        self.consumers.append(consumer)
        return consumer, agent

    async def tick(self, consumer, elapsed):
        self.now = 1000 + elapsed
        consumer._drain_mailbox()
        consumer.update_metrics()
        await consumer.session.queue.drain()

    async def waiting(self, topic='a'):
        consumer, agent = self.consumer(topic)
        agent.step_callback(1)
        agent.tool_start_callback('tool-1', 'terminal', {'command': 'synthetic wait'})
        await self.tick(consumer, 0)
        return consumer, agent

    async def test_long_wait_bounds_staleness_and_reduces_card_and_store_work(self):
        consumer, _ = await self.waiting()
        for elapsed in range(1, 191):
            await self.tick(consumer, elapsed)
            self.assertLessEqual(elapsed - consumer.session.phase.metrics['elapsed'], 10)
        # A fixed 2-second timer requires 96 snapshots over the same 190 s.
        self.assertLessEqual(self.fake.counts['create'] + self.fake.counts['update'], 28)
        self.assertLess(self.writes['store_write'], 150)
        self.assertEqual(len(self.fake.cards), 1)
        # High-frequency consumer polls themselves must not query ETA history.
        before = self.writes.copy()
        for _ in range(100):
            consumer.update_metrics()
        self.assertEqual(before, self.writes)

    async def test_model_only_wait_stays_current_without_tool_events(self):
        consumer, agent = self.consumer()
        agent.step_callback(1)
        consumer.on_commentary("正在处理")
        for elapsed in range(191):
            await self.tick(consumer, elapsed)
            self.assertLessEqual(elapsed - consumer.session.phase.metrics['elapsed'], 10)
        self.assertLessEqual(self.fake.counts['create'] + self.fake.counts['update'], 28)
        self.assertLessEqual(self.writes['store_write'], 60)
        self.now += .1
        self.assertTrue(await consumer.finalize_from_host('完成'))
        self.assertEqual(consumer.session.phase.seal, 'closed')

    async def test_tool_completion_next_loop_and_new_usage_bypass_quiet_timer(self):
        consumer, agent = await self.waiting()
        await self.tick(consumer, 40)
        self.now = 1041
        agent.tool_complete_callback('tool-1', 'terminal', {}, {'output': '361', 'exit_code': 0})
        agent.session_prompt_tokens = 80
        agent.session_completion_tokens = 20
        agent._last_turn_usage = {'prompt_tokens': 80, 'completion_tokens': 20}
        agent.step_callback(2)
        await self.tick(consumer, 41)
        metrics = consumer.session.phase.metrics
        self.assertEqual((metrics['iteration'], metrics['tools_done'], metrics['elapsed']), (2, 1, 41))
        self.assertEqual(metrics['usage']['output'], 20)
        self.assertEqual(consumer.session.phase.tools['tool-1']['state'], 'done')
        await self.tick(consumer, 43)
        self.assertEqual(consumer.session.phase.metrics['elapsed'], 43)

    async def test_reported_usage_during_wait_is_visible_within_two_seconds(self):
        consumer, agent = await self.waiting()
        await self.tick(consumer, 40)
        agent.session_completion_tokens = 12
        agent._last_turn_usage = {'completion_tokens': 12}
        for elapsed in (41, 42, 43):
            await self.tick(consumer, elapsed)
        self.assertEqual(consumer.session.phase.metrics['usage']['output'], 12)
        self.assertEqual(consumer.session.phase.metrics['elapsed'], 43)

    async def test_confirmation_wait_uses_quiet_timer_and_resume_bypasses_it(self):
        consumer, agent = await self.waiting()
        consumer.close_for_approval_prompt()
        await self.tick(consumer, 1)
        phase = consumer.session.phase
        self.assertTrue(phase.metrics['waiting'])
        self.assertEqual(phase.metrics['elapsed'], 1)
        before = self.fake.counts['update']
        for elapsed in range(2, 31):
            await self.tick(consumer, elapsed)
        self.assertEqual(self.fake.counts['update'] - before, 2)
        self.assertNotIn('approval', phase.tools)
        agent.step_callback(2)
        await self.tick(consumer, 31)
        self.assertFalse(phase.metrics['waiting'])
        self.assertEqual(phase.metrics['elapsed'], 31)
        self.assertFalse(phase.terminal)

    async def test_body_delta_and_final_do_not_wait_for_quiet_deadline(self):
        consumer, _ = await self.waiting()
        await self.tick(consumer, 40)
        self.now = 1041
        consumer.on_delta('正文立即可见')
        await self.tick(consumer, 41)
        self.assertEqual(self.fake.history[-1][2], '正文立即可见')
        self.now = 1041.5
        self.assertTrue(await consumer.finalize_from_host('权威完整终稿'))
        phase = consumer.session.phase
        self.assertEqual((phase.body, phase.delivery, phase.seal), ('权威完整终稿', 'confirmed', 'closed'))
        self.assertEqual(phase.metrics['elapsed'], 41)
        before = self.fake.counts.copy()
        await self.tick(consumer, 100)
        self.assertEqual(self.fake.counts, before)
        self.assertEqual(phase.metrics['elapsed'], 41)

    async def test_stop_during_quiet_wait_freezes_current_time(self):
        consumer, _ = await self.waiting()
        await self.tick(consumer, 40)
        self.now = 1041
        consumer._run_still_current = lambda: False
        await consumer.run()
        phase = consumer.session.phase
        self.assertEqual((phase.terminal, phase.metrics['elapsed'], phase.seal), ('cancel', 41, 'closed'))
        self.assertEqual(len(self.fake.cards), 1)

    async def test_topics_are_independent_and_silent_runs_stay_invisible(self):
        first, _ = await self.waiting('a')
        await self.tick(first, 40)
        second, _ = self.consumer('b')
        self.now = 1041
        second.update_metrics()
        self.assertEqual(len(self.fake.cards), 1)
        self.assertEqual(second.session.phase.metrics, {})
        second.on_commentary('正在检查第二个话题')
        await self.tick(second, 41)
        await self.tick(second, 43)
        self.assertEqual(len(self.fake.cards), 2)
        self.assertEqual(second.session.phase.metrics['elapsed'], 3)
        self.assertEqual(first.session.phase.metrics['elapsed'], 40)
        first.telemetry.waiting = True
        await self.tick(first, 43)
        self.assertTrue(first.session.phase.metrics['waiting'])
        self.assertFalse(second.session.phase.metrics['waiting'])
