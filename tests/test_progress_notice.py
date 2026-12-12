"""Only the native heartbeat producer may share the managed card's progress."""
import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS
import tempfile
import unittest
from unittest.mock import patch

from moonawn_feishu.engine import Engine
from moonawn_feishu.fake_lark import FakeLark
from moonawn_feishu.model import Route
from moonawn_feishu.runtime import Runtime, Scope
from moonawn_feishu.store import Store
from moonawn_feishu.plugin import Dispatch, ManagedConsumer, _dispatch, adapter_class, install_progress_hook


class ProgressTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / 'test.db')
        self.runtime = Runtime(Engine(self.store, FakeLark()))
        self.sent, self.edited = [], []
        outer = self
        class Native:
            async def send(self, chat_id, content, reply_to=None, metadata=None):
                outer.sent.append(content)
                return NS(success=True, message_id='native-progress')
            async def edit_message(self, chat_id, message_id, content, *, finalize=False):
                outer.edited.append((chat_id, message_id, content))
                return NS(success=True)
        self.adapter = adapter_class(Native)()
        self.adapter._moonawn = self.runtime
        self.scope = Scope(Route('tenant', 'bot', 'profile', 'chat', 'topic'), 'session', 'inbound')
        self.dispatch = Dispatch(self.adapter, self.scope)
        self.token = _dispatch.set(self.dispatch)
        self.consumer = ManagedConsumer(self.adapter, 'chat')
        self.ctx = NS(source=NS(chat_id='chat'), session_key='session', stream_consumer_holder=[self.consumer])
        adapter = self.adapter
        class Host:
            def _delivery_adapter_for(self, source): return adapter
            async def _run_agent_notify_long_running(self, disp, turn_ctx, _executor_task_holder):
                return await adapter.send('chat', 'any localized heartbeat', metadata={'interim': True})
        self.Host = Host
        self.original = Host._run_agent_notify_long_running
        self.undo = install_progress_hook(Host)
        module = ModuleType('gateway.platforms.base')
        module.SendResult = lambda **kw: NS(**kw)
        self.module_patch = patch.dict('sys.modules', {'gateway.platforms.base': module})
        self.module_patch.start()

    async def asyncTearDown(self):
        if self.adapter._moonawn_reactions:
            await self.adapter._moonawn_reactions.close()
        self.undo()
        self.assertIs(self.Host._run_agent_notify_long_running, self.original)
        self.module_patch.stop()
        _dispatch.reset(self.token)
        await self.runtime.close()
        self.store.close()
        self.tmp.cleanup()

    async def test_visible_card_absorbs_only_heartbeat_not_approval_or_matching_text(self):
        self.consumer.session.phase.message_id = 'visible-card'
        await self.Host()._run_agent_notify_long_running(None, self.ctx, [None])
        self.assertEqual(self.sent, [])
        await self.adapter.send('chat', 'any localized heartbeat', metadata={'interim': True})
        await self.adapter.send('chat', 'Approval required', metadata={'interim': True})
        self.assertEqual(self.sent, ['any localized heartbeat', 'Approval required'])
        self.assertEqual(self.edited, [])

    async def test_first_native_heartbeat_starts_one_sustained_card_before_text(self):
        phase = self.consumer.session.phase
        transport = self.runtime.engine.transport
        host = self.Host()
        self.assertFalse(phase.create_attempted)
        await host._run_agent_notify_long_running(None, self.ctx, [None])
        self.assertTrue(phase.message_id)
        first_id = phase.message_id
        card = transport.cards[phase.card_id]["card"]
        self.assertEqual([e["element_id"] for e in card["body"]["elements"]], ["status", "stream_state", "metrics_rule", "metrics"])
        counts = dict(transport.counts)
        await host._run_agent_notify_long_running(None, self.ctx, [None])
        self.assertEqual(counts, dict(transport.counts))
        self.consumer.session.emit("snapshot", "第一段")
        await self.consumer.session.queue.drain()
        self.assertTrue(await self.consumer.session.commit("完整答复"))
        self.assertEqual(phase.message_id, first_id)
        self.assertEqual(self.sent, [])
        self.assertNotIn("stream_state", str(transport.cards[phase.card_id]["card"]))

    async def test_without_visible_card_native_notice_closes_in_background(self):
        self.runtime.engine.transport.fail_next('create', 'reject')
        release, entered = asyncio.Event(), asyncio.Event()
        native = self.adapter.__class__.__mro__[1]
        original = native.edit_message
        async def delayed(*args, **kw):
            entered.set()
            await release.wait()
            return await original(*args, **kw)
        with patch.object(native, 'edit_message', delayed):
            await asyncio.wait_for(self.Host()._run_agent_notify_long_running(None, self.ctx, [None]), 1)
            await entered.wait()
            self.assertEqual(len(self.sent), 1)
            self.assertEqual(self.edited, [])
            release.set()
            await self.adapter._moonawn_reactions.close()
        self.assertEqual(self.edited[0][:2], ('chat', 'native-progress'))
        self.assertNotIn('完成', self.edited[0][2])  # no invented successful outcome

    async def test_other_session_and_other_consumer_preserve_native_notice(self):
        self.consumer.session.phase.message_id = 'visible-card'
        self.ctx.session_key = 'other-session'
        await self.Host()._run_agent_notify_long_running(None, self.ctx, [None])
        self.assertEqual(len(self.sent), 1)
        self.assertIsNone(self.adapter._moonawn_reactions)
        self.ctx.session_key = 'session'
        self.ctx.stream_consumer_holder = [object()]
        await self.Host()._run_agent_notify_long_running(None, self.ctx, [None])
        self.assertEqual(len(self.sent), 2)

    async def test_failed_delivery_does_not_hide_native_heartbeat(self):
        phase = self.consumer.session.phase
        phase.message_id, phase.delivery = 'visible-card', 'attention'
        await self.Host()._run_agent_notify_long_running(None, self.ctx, [None])
        self.assertEqual(len(self.sent), 1)

    async def test_native_only_dispatch_does_not_claim_progress(self):
        self.dispatch.native_only = True
        self.consumer.session.phase.message_id = 'visible-card'
        await self.Host()._run_agent_notify_long_running(None, self.ctx, [None])
        self.assertEqual(len(self.sent), 1)
        self.assertIsNone(self.adapter._moonawn_reactions)
