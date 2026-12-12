from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from moonawn_feishu.engine import Engine
from moonawn_feishu.fake_lark import FakeLark
from moonawn_feishu.model import Conflict, Event, Route
from moonawn_feishu.render import body_text, render, safe_tool_label
from moonawn_feishu.runtime import CapacityExceeded, Mailbox, Runtime, Scope
from moonawn_feishu.store import Store


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    def test_group_lead_is_bounded_and_never_blocks_tool_or_final(self):
        box = Mailbox()
        with patch("moonawn_feishu.runtime.time.monotonic", return_value=5) as clock:
            box.delta("**周六")
            box.tool("one", "terminal", "running")
            text, tools, _ = box.drain(group_lead=True)
            self.assertIsNone(text)
            self.assertEqual(len(tools), 1)
            clock.return_value = 5.025
            box.delta("到场率最高。**")
            self.assertEqual(box.drain(group_lead=True)[0], "**周六到场率最高。**")
            box.delta(None)
            box.delta("**慢")
            self.assertIsNone(box.drain(group_lead=True)[0])
            clock.return_value = 5.13
            self.assertEqual(box.drain(group_lead=True)[0], "**慢")
            box.delta(None)
            box.delta("**短")
            box.finish()
            self.assertEqual(box.drain(group_lead=True)[0], "**短")

    def test_explicit_interim_is_not_lost_or_mixed_into_the_answer(self):
        box = Mailbox()
        box.delta("<think>private</think>\n正在核对 token=demo-secret")
        box.delta(None, interim=True)
        text, _, _, note = box.drain(include_progress=True)
        self.assertFalse(text)
        self.assertIn("正在核对", note)
        self.assertNotIn("private", note)
        self.assertNotIn("demo-secret", note)
        box.delta("前言")
        box.delta(None, interim=True)
        box.delta("正文")
        text, _, _, note = box.drain(include_progress=True)
        self.assertEqual((text, note), ("正文", ""))
        box.commentary("<think>private</think>\nNO_REPLY")
        self.assertFalse(box.drain(include_progress=True)[3])

    async def test_river_first_tool_wakes_the_card_before_any_text(self):
        runtime = Runtime(self.engine, interval=30)
        header = dict(style="starflow", edition="river", png="still", tool="wake")
        session = runtime.begin(replace(self.scope, header=header))
        session.emit("tool", "read_file", tool_id="a", tool_state="running")
        self.assertTrue(session.queue.wake.is_set())
        await session.queue.drain()
        self.assertTrue(session.phase.card_id)
        await session.commit("正文")
        self.assertEqual(session.phase.delivery, "confirmed")

    async def test_native_first_public_snapshot_wakes_without_disabling_coalescing(self):
        runtime = Runtime(self.engine, interval=30)
        session = runtime.begin(replace(self.scope, header={"style": "starflow"}))
        session.emit("snapshot", "<think>private")
        self.assertFalse(session.queue.wake.is_set())
        session.emit("snapshot", "库存")
        await asyncio.wait_for(session.queue.drain(), 1)
        self.assertEqual(self.fake.history[-1][2], "库存")
        session.emit("snapshot", "库存核对")
        self.assertFalse(session.queue.wake.is_set())
        self.assertTrue(await asyncio.wait_for(session.commit("库存核对完成"), 1))
        self.assertEqual(self.fake.counts["create"], 1)
        self.assertEqual(session.phase.seal, "closed")

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "test.db")
        self.fake = FakeLark()
        self.engine = Engine(self.store, self.fake)
        self.runtime = Runtime(self.engine, interval=.001)
        self.scope = Scope(Route("t", "b", "p", "chat", "thread", "canonical-anchor"), "session", "raw-inbound")
        self.block = patch.object(socket.socket, "connect", side_effect=AssertionError("network forbidden"))
        self.block.start()

    async def asyncTearDown(self):
        await self.runtime.close()
        self.block.stop()
        self.store.close()
        self.tmp.cleanup()

    async def test_recovery_slow_topic_does_not_block_other_topic_and_continuation(self):
        other = replace(self.scope, route=replace(self.scope.route, thread="other", anchor="other-root"),
                        session_key="other", inbound_message_id="other-message")
        a, b = self.runtime.begin(self.scope), self.runtime.begin(other)
        def freeze(session, text):
            self.engine.accept(Event(session.identity, "final", 1, "final", text))
        freeze(a, "A")
        same_topic = self.runtime.begin(replace(self.scope, inbound_message_id="next-A",
                                                route=replace(self.scope.route, anchor="other-A-anchor")))
        freeze(same_topic, "同话题下一条")
        freeze(b, "B")
        followup = self.runtime.begin(other, continuation=True)
        freeze(followup, "B 补充")
        release, waiting, other_done = asyncio.Event(), asyncio.Event(), asyncio.Event()
        original_read = self.fake.read
        async def slow_read(route, ref):
            if route == self.scope.route:
                waiting.set()
                await release.wait()
            if ref.card_id == followup.phase.card_id:
                other_done.set()
            return await original_read(route, ref)
        with patch.object(self.fake, "read", slow_read):
            recovery = asyncio.create_task(self.runtime.recover_once())
            try:
                await asyncio.wait_for(waiting.wait(), 1)
                await asyncio.wait_for(other_done.wait(), 1)
                self.assertEqual(a.phase.delivery, "pending")
                self.assertFalse(same_topic.phase.create_attempted)
                self.assertEqual([s.phase.seal for s in (b, followup)], ["closed", "closed"])
            finally:
                release.set()
                await recovery
        self.assertEqual(self.runtime.recovered, 4)
        self.assertEqual([c["route"] for c in self.fake.cards.values()].count(other.route), 2)

    async def test_raw_inbound_distinguishes_same_topic_same_final(self):
        a = self.runtime.begin(self.scope)
        await a.commit("同样正文")
        b = self.runtime.begin(replace(self.scope, inbound_message_id="next-inbound"))
        await b.commit("同样正文")
        self.assertEqual(len(self.fake.cards), 2)

    async def test_changed_anchor_for_same_inbound_is_detected(self):
        self.runtime.begin(self.scope)
        with self.assertRaises(Conflict):
            self.runtime.begin(replace(self.scope, route=replace(self.scope.route, anchor="wrong-anchor")))

    async def test_explicit_continuation_never_replaces_main(self):
        main = self.runtime.begin(self.scope)
        await main.commit("完整主稿")
        followup = self.runtime.begin(self.scope, continuation=True)
        await followup.commit("完整补稿")
        self.assertEqual([body_text(c["card"]) for c in self.fake.cards.values()], ["完整主稿", "完整补稿"])
        with self.assertRaises(Conflict): await main.commit("短补稿")

    async def test_failure_final_delivered_once_on_repeated_host_fallback(self):
        reply = self.runtime.begin(self.scope)
        self.assertTrue(await reply.commit("本次执行未完成。", failed=True))
        self.assertTrue(await reply.commit("本次执行未完成。"))
        self.assertEqual(len(self.fake.cards), 1)
        self.assertEqual(reply.phase.terminal, "error")

    async def test_mailbox_delta_burst_is_lossless_and_terminal_reserved(self):
        box = Mailbox(max_chars=100000)
        await asyncio.to_thread(lambda: [box.delta("甲") for _ in range(20000)])
        box.finish("权威最终正文")
        box.delta("迟到")
        text, tools, done = box.drain()
        self.assertEqual(text, "甲" * 20000)
        self.assertTrue(done)
        self.assertEqual(box.final_candidate, "权威最终正文")

    async def test_preview_capacity_does_not_drop_authoritative_final(self):
        box = Mailbox(max_chars=3)
        box.delta("前缀")
        box.delta("超过容量的内容")
        box.finish("完整终稿")
        self.assertTrue(box.overflow)
        self.assertEqual(box.final_candidate, "完整终稿")

    async def test_construction_on_hermes_worker_thread_keeps_sqlite_safe(self):
        reply = await asyncio.to_thread(self.runtime.begin, self.scope)
        self.assertTrue(await reply.commit("跨线程后交付"))

    async def test_capacity_rejects_new_turn_explicitly(self):
        self.runtime.max_active = 1
        self.runtime.begin(self.scope)
        with self.assertRaises(CapacityExceeded):
            self.runtime.begin(replace(self.scope, inbound_message_id="second"))
        self.assertEqual(len(self.fake.cards), 0)

    async def test_background_recovery_retries_rate_limit_without_new_event(self):
        now = [10.0]
        self.engine.clock = lambda: now[0]
        reply = self.runtime.begin(self.scope)
        self.fake.fail_next("create", "rate_limit")
        self.assertFalse(await reply.commit("完整终稿"))
        now[0] += 3
        await self.runtime.recover_once()
        self.assertTrue(self.engine.confirmed(reply.identity, "完整终稿"))

    async def test_backoff_orders_same_topic_across_sweeps_and_allows_other_topic(self):
        now = [10.0]
        self.engine.clock = lambda: now[0]
        first = self.runtime.begin(self.scope)
        second = self.runtime.begin(replace(self.scope, inbound_message_id="next",
                                            route=replace(self.scope.route, anchor="another-anchor")))
        other = self.runtime.begin(replace(self.scope, inbound_message_id="parallel",
                                           route=replace(self.scope.route, thread="parallel", anchor="parallel-anchor")))
        for session, text in ((first, "first"), (second, "second"), (other, "parallel")):
            self.engine.accept(Event(session.identity, "final", 1, "final", text))
        # The head repeatedly receives a definite, retryable refusal.
        for _ in range(14):
            self.fake.fail_next("create", "rate_limit")
            await self.runtime.recover_once()
            self.assertEqual(first.phase.delivery, "pending")
            self.assertFalse(second.phase.create_attempted)
            self.assertEqual(other.phase.delivery, "confirmed")
            attempts = self.fake.counts["create"]
            await self.runtime.recover_once()
            self.assertEqual(self.fake.counts["create"], attempts)
            now[0] += 3
        await self.runtime.recover_once()
        self.assertEqual([event[2] for event in self.fake.history if event[0] == "create"],
                         ["parallel", "first", "second"])

    async def test_unavailable_predecessor_holds_only_its_own_continuation(self):
        main = self.runtime.begin(self.scope)
        self.fake.fail_next("create", "withdrawn")
        self.assertFalse(await main.commit("original"))
        followup = self.runtime.begin(self.scope, continuation=True)
        next_turn = self.runtime.begin(replace(self.scope, inbound_message_id="next"))
        for session in (followup, next_turn):
            self.engine.accept(Event(session.identity, "final", 1, "final", "same body"))
        await self.runtime.recover_once()
        self.assertEqual((followup.phase.delivery, followup.phase.diagnostic),
                         ("attention", "previous_delivery_unavailable"))
        self.assertFalse(followup.phase.create_attempted)
        self.assertEqual(next_turn.phase.delivery, "confirmed")

    async def test_recovery_preserves_readback_identity_diagnostic(self):
        session = self.runtime.begin(self.scope)
        self.engine.accept(Event(session.identity, "final", 1, "final", "original"))
        self.fake.fail_next("read", "wrong_identity")
        await self.runtime.recover_once()
        self.assertEqual((session.phase.delivery, session.phase.diagnostic),
                         ("attention", "readback_identity_mismatch"))

    async def test_rate_limited_seal_leaves_confirmed_body_and_releases_lane(self):
        now = [10.0]
        self.engine.clock = lambda: now[0]
        first = self.runtime.begin(self.scope)
        self.fake.fail_next("close", "rate_limit")
        await first.commit("first")
        self.assertEqual((first.phase.delivery, first.phase.seal), ("confirmed", "open"))
        second = self.runtime.begin(replace(self.scope, inbound_message_id="second"))
        self.engine.accept(Event(second.identity, "final", 1, "final", "second"))
        await self.runtime.recover_once()
        self.assertEqual((first.phase.seal, second.phase.delivery), ("open", "confirmed"))
        now[0] += 3
        await self.runtime.recover_once()
        self.assertEqual(first.phase.seal, "closed")
        self.assertEqual(len(self.fake.cards), 2)

    async def test_compaction_keeps_dedup_and_unresolved_body(self):
        reply = self.runtime.begin(self.scope)
        await reply.commit("旧正文")
        reply.phase.updated_at = 1
        self.store.save(reply.phase)
        unresolved = self.runtime.begin(replace(self.scope, inbound_message_id="pending"))
        self.fake.fail_next("create", "lost_ack")
        await unresolved.commit("必须保留的未确认正文")
        unresolved.phase.updated_at = 1
        self.store.save(unresolved.phase)
        self.assertEqual(self.runtime.compact(retention_days=0), 1)
        self.assertTrue(self.engine.confirmed(reply.identity, "旧正文"))
        self.assertEqual(unresolved.phase.body, "必须保留的未确认正文")
        again = self.runtime.begin(self.scope)
        await again.commit("旧正文")
        self.assertEqual(len(self.fake.cards), 2)

    async def test_backup_uses_independent_snapshot_with_correct_receipts(self):
        reply = self.runtime.begin(self.scope)
        await reply.commit("终稿")
        dest = Path(self.tmp.name) / "snapshot.db"
        self.store.backup(dest)
        other = Store(dest)
        try: self.assertEqual(other.all()[0].content_hash, reply.phase.content_hash)
        finally: other.close()

    async def test_tool_chrome_hides_internal_paths_and_secrets(self):
        label = safe_tool_label("读取 /Users/private/key.txt token=abc123 <at id=all>所有人</at>")
        self.assertNotIn("/Users", label)
        self.assertNotIn("abc123", label)
        self.assertNotIn("<at", label)

    async def test_rendering_preserves_body_with_variable_code_fences(self):
        reply = self.runtime.begin(self.scope)
        body = "中文\n\n````md\n```python\nprint(1)\n```\n````\n\n|A|B|\n|-|-|\n|长文|1|\n"
        await reply.commit(body)
        self.assertEqual(body_text(render(reply.phase)), body)

    async def test_cancel_followed_by_late_output_preserves_cancelled_card(self):
        reply = self.runtime.begin(self.scope)
        reply.emit("snapshot", "已生成部分")
        await reply.cancel()
        reply.emit("snapshot", "迟到正文")
        self.assertEqual(reply.phase.body, "已生成部分")
        self.assertEqual(reply.phase.terminal, "cancel")

    async def test_restart_seals_partial_without_claiming_completed_final(self):
        reply = self.runtime.begin(self.scope)
        reply.emit("snapshot", "重启前部分内容")
        await reply.queue.drain()
        self.runtime.start()
        await self.runtime.recover_once()
        self.assertEqual(reply.phase.terminal, "cancel")
        self.assertEqual(reply.phase.seal, "closed")
        self.assertFalse(self.engine.confirmed(reply.identity, "重启前部分内容"))
