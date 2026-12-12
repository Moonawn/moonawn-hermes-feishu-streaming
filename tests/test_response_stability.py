"""Slow cosmetic APIs must not gate real work; correlated timing stays private."""
import asyncio
from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile
import threading
from types import ModuleType, SimpleNamespace as NS
import unittest
from unittest.mock import patch

from moonawn_feishu.diagnostics import Diagnostics
from moonawn_feishu.engine import Engine
from moonawn_feishu.fake_lark import FakeLark
from moonawn_feishu.model import Event, Identity, Route
from moonawn_feishu.plugin import adapter_class
from moonawn_feishu.reactions import ProcessingReactions
from moonawn_feishu.store import Store
from moonawn_feishu.tool_display import native_preview
from moonawn_feishu.trace import TraceBook, current_trace, trace_scope


class TimingTests(unittest.TestCase):
    def test_book_is_bounded_and_exports_no_private_identifiers(self):
        book = TraceBook(limit=4)
        for n in range(20):
            run = book.begin(f'private-message-{n}')
            book.associate(f'private-phase-{n}', run)
            run.mark('received')
            run.record('sdk_request', .1)
        value = json.dumps(book.snapshot())
        self.assertNotIn('private', value)
        self.assertEqual(len(book.snapshot()), 4)
        self.assertIsNone(book.find('private-phase-0'))
        self.assertEqual(book.find('private-phase-19').number, 20)
        with self.assertRaises(ValueError): run.mark('private-message')

    def test_context_is_restored_even_when_native_operation_fails(self):
        book = TraceBook()
        first, second = book.begin('first'), book.begin('second')
        with trace_scope(first):
            with self.assertRaises(LookupError), trace_scope(second):
                raise LookupError()
            self.assertIs(current_trace(), first)
        self.assertIsNone(current_trace())

    def test_multiline_script_displays_complete_category_without_source(self):
        display = ModuleType('agent.display')
        display.prepare_tool_preview = lambda name, args, **kw: NS(text=args['command'])
        commands = [('python3 -c "\nprivate source\n"', 'Python 脚本'),
                    ('node <<JS\nprivate source\nJS', 'JavaScript 脚本'),
                    ('bash -c "\nprivate source\n"', 'Shell 脚本'),
                    ('env PYTHONPATH=private python - <<EOF\nprivate source\nEOF', '多行命令')]
        with patch.dict(sys.modules, {'agent.display': display}):
            for command, category in commands:
                args = {'command': command}
                result = native_preview('terminal', args)
                self.assertEqual(result, category + ' · 多行内容已省略')
                self.assertEqual(args['command'], command)
                self.assertNotIn('private', result)


class StabilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_recovery_already_waiting_for_writer_does_not_reread_settled_final(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / 'delivery.db')
            fake = FakeLark()
            reading, release = asyncio.Event(), asyncio.Event()
            original_read, reads = fake.read, []
            async def delayed(*args):
                reads.append(1)
                reading.set()
                await release.wait()
                return await original_read(*args)
            fake.read = delayed
            engine = Engine(store, fake)
            identity = Identity(Route('tenant', 'bot', 'profile', 'chat'), 'run')
            engine.accept(Event(identity, 'begin', 1, 'begin'))
            engine.accept(Event(identity, 'final', 2, 'final', '完整终稿'))
            writer = asyncio.create_task(engine.sync(identity.key))
            await reading.wait()
            recovery = asyncio.create_task(engine.sync(identity.key))
            await asyncio.sleep(0)
            self.assertFalse(recovery.done())
            release.set()
            first, second = await asyncio.gather(writer, recovery)
            self.assertEqual((second.delivery, second.seal), ('confirmed', 'closed'))
            self.assertEqual(len(reads), 1, 'settled final must not repeat a remote read')
            store.close()

    async def test_concurrent_runs_and_worker_timings_do_not_mix(self):
        monitor = Diagnostics(Path('unused'), lambda: {})
        async def run(key, seconds):
            trace = monitor.traces.begin(key)
            with trace_scope(trace):
                await asyncio.sleep(0)
                await asyncio.to_thread(monitor.record, 'sdk_request', seconds)
                monitor.record('health_write', 99)
        await asyncio.gather(run('private-a', 1), run('private-b', 2))
        rows = monitor.snapshot()['runs']
        self.assertEqual([r['stages']['sdk_request']['total_ms'] for r in rows], [1000, 2000])
        self.assertTrue(all('health_write' not in r['stages'] for r in rows))

    async def test_slow_indicator_cannot_delay_agent_or_final_and_late_ack_is_removed(self):
        started, release = asyncio.Event(), asyncio.Event()
        calls = []
        class Native:
            async def on_processing_start(self, event):
                started.set()
                await release.wait()
                calls.append('start-ack')
            async def on_processing_complete(self, event, outcome):
                calls.append(('remove', outcome))
        adapter = adapter_class(Native)()
        adapter._moonawn = object()
        event = NS(message_id='private-a')
        await asyncio.wait_for(adapter.on_processing_start(event), .2)
        await started.wait()
        calls.append('agent-executed')
        await asyncio.wait_for(adapter.on_processing_complete(event, 'failure'), .2)
        calls.append('final-delivered')
        self.assertEqual(calls, ['agent-executed', 'final-delivered'])
        release.set()
        await adapter._moonawn_reactions.close()
        self.assertEqual(calls, ['agent-executed', 'final-delivered', 'start-ack', ('remove', 'failure')])

    async def test_slow_topic_does_not_block_another_topics_indicator_cleanup(self):
        queue = ProcessingReactions()
        release, completed = asyncio.Event(), asyncio.Event()
        async def fast(): pass
        async def slow(): await release.wait()
        async def done(): completed.set()
        queue.start('slow-a', slow)
        queue.start('fast-b', fast)
        queue.complete('slow-a', fast)
        queue.complete('fast-b', done)
        await asyncio.wait_for(completed.wait(), .2)
        self.assertFalse(release.is_set())
        release.set()
        await queue.close()

    async def test_indicator_bound_dedup_and_failure_do_not_spawn_unbounded_tasks(self):
        queue = ProcessingReactions(limit=2)
        release, calls = asyncio.Event(), []
        async def slow(): await release.wait()
        async def fail(): raise LookupError('private data')
        async def complete(): calls.append('done')
        queue.start('a', slow); queue.start('b', fail); queue.start('a', fail)
        queue.start('c', slow)
        queue.complete('a', complete); queue.complete('a', complete)
        queue.complete('b', complete)
        self.assertEqual(len(queue.pending), 2)
        self.assertEqual(queue.skipped, 1)
        release.set()
        await queue.close()
        self.assertEqual(calls, ['done', 'done'])
        self.assertFalse(queue.pending)

    async def test_inactive_plugin_preserves_native_hook_return_and_exception(self):
        class Native:
            async def on_processing_start(self, event): return 'native'
            async def on_processing_complete(self, event, outcome): raise LookupError('native')
        adapter = adapter_class(Native)()
        self.assertEqual(await adapter.on_processing_start(NS()), 'native')
        with self.assertRaisesRegex(LookupError, 'native'):
            await adapter.on_processing_complete(NS(), None)

    async def test_slow_health_file_does_not_suspend_heartbeat_sampling(self):
        with tempfile.TemporaryDirectory() as tmp:
            monitor = Diagnostics(Path(tmp) / 'health.json', lambda: {}, interval=.01)
            release = threading.Event()
            entered = asyncio.Event()
            loop = asyncio.get_running_loop()
            def write(data):
                if data['running']:
                    loop.call_soon_threadsafe(entered.set)
                    release.wait(2)
            monitor._write_snapshot = write
            monitor.start()
            try:
                await entered.wait()
                for _ in range(40):
                    if monitor.skipped_writes >= 2: break
                    await asyncio.sleep(.01)
                self.assertGreaterEqual(monitor.skipped_writes, 2)
                self.assertFalse(monitor._writer.done())
            finally:
                release.set()
                await monitor.close()

    async def test_verified_closed_card_does_not_send_redundant_seal(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / 'delivery.db')
            fake = FakeLark()
            original_read = fake.read
            async def closed(*args): return replace(await original_read(*args), closed=True)
            async def unnecessary(*args): raise AssertionError('closed card resealed')
            fake.read, fake.close = closed, unnecessary
            engine = Engine(store, fake)
            book = TraceBook()
            identity = Identity(Route('tenant', 'bot', 'profile', 'chat'), 'run')
            trace = book.begin('private-message')
            book.associate(identity.key, trace)
            engine.trace_for = book.find
            engine.accept(Event(identity, 'begin', 1, 'begin'))
            engine.accept(Event(identity, 'final', 2, 'final', '完整终稿'))
            with trace_scope(book.begin('unrelated-worker')):
                phase = await engine.sync(identity.key)
            self.assertEqual((phase.delivery, phase.seal), ('confirmed', 'closed'))
            self.assertIn('first_card_ack', trace.snapshot()['marks_ms'])
            self.assertIn('confirmed', trace.snapshot()['marks_ms'])
            self.assertEqual(book.find('unrelated-worker').snapshot()['marks_ms'], {})
            store.close()
