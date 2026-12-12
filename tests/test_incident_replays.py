"""Combined incident schedules; synthetic I/O, temporary stores, no live accounts."""
import asyncio
from dataclasses import replace
from pathlib import Path
import random
import tempfile
import unittest

from moonawn_feishu.engine import Engine
from moonawn_feishu.fake_lark import FakeLark
from moonawn_feishu.model import Route
from moonawn_feishu.render import body_text
from moonawn_feishu.runtime import Runtime, Scope
from moonawn_feishu.store import Store


class IncidentReplayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'replay.db'
        self.store = Store(self.path)
        self.fake = FakeLark()
        self.runtime = Runtime(Engine(self.store, self.fake), interval=.001)
        self.a = Scope(Route('app', 'bot', 'profile', 'chat', 'topic-a', 'anchor-a'), 'a', 'inbound-a')
        self.b = replace(self.a, route=replace(self.a.route, thread='topic-b', anchor='anchor-b'),
                         session_key='b', inbound_message_id='inbound-b')

    async def asyncTearDown(self):
        await self.runtime.close()
        self.store.close()
        self.tmp.cleanup()

    async def reopen(self):
        # This is a closed-store recovery replay, NOT a gateway crash test.
        await self.runtime.close()
        self.store.close()
        self.store = Store(self.path)
        self.runtime = Runtime(Engine(self.store, self.fake), interval=.001)

    async def test_interleaved_topics_short_final_and_duplicate_inbound(self):
        for seed in (7, 19, 53):
            with self.subTest(seed=seed):
                scopes = [replace(s, inbound_message_id=f'{s.inbound_message_id}-{seed}') for s in (self.a, self.b)]
                replies = [self.runtime.begin(s) for s in scopes]
                rng = random.Random(seed)
                for seq in range(1, 41):
                    index = rng.randrange(2)
                    replies[index].emit('snapshot', f'topic-{index} preview {seq} ' * 20)
                    replies[index].emit('metrics', data={'iteration': index + 1, 'elapsed': 10 + index})
                    if seq % 5 == 0:
                        await asyncio.gather(*(r.queue.drain() for r in replies))
                finals = ['A 短终稿，尾标 A-END', 'B 短终稿，尾标 B-END']
                self.assertEqual(await asyncio.gather(*(r.commit(t) for r, t in zip(replies, finals))), [True, True])
                count = len(self.fake.cards)
                for index, (scope, reply, final) in enumerate(zip(scopes, replies, finals)):
                    replay = self.runtime.begin(scope)
                    self.assertTrue(await replay.commit(final))
                    reply.emit('snapshot', '迟到正文不得复活')
                    reply.emit('metrics', data={'iteration': 999})
                    await reply.queue.drain()
                    card = self.fake.cards[reply.phase.card_id]
                    self.assertEqual((card['route'], body_text(card['card']), card['closed']), (scope.route, final, True))
                    self.assertEqual(reply.phase.metrics['iteration'], index + 1)
                self.assertEqual(len(self.fake.cards), count)
                self.assertFalse(self.fake.messages)

    async def test_unknown_final_cancel_other_topic_reopen_and_continue(self):
        a, b = self.runtime.begin(self.a), self.runtime.begin(self.b)
        for reply, text in ((a, 'A 预览'), (b, 'B 已生成部分')):
            reply.emit('snapshot', text)
            await reply.queue.drain()
        a_card, b_card = a.phase.card_id, b.phase.card_id
        self.fake.fail_next('update', 'lost_ack')
        self.assertFalse(await a.commit('A 完整终稿 END'))
        await b.cancel()
        b.emit('final', 'B 迟到终稿')
        await b.queue.drain()
        await self.reopen()
        await self.runtime.recover_once()
        recovered_a = self.runtime.engine.phases[a.identity.key]
        recovered_b = self.runtime.engine.phases[b.identity.key]
        self.assertEqual((recovered_a.card_id, recovered_a.body, recovered_a.delivery, recovered_a.seal),
                         (a_card, 'A 完整终稿 END', 'confirmed', 'closed'))
        self.assertEqual((recovered_b.card_id, recovered_b.body, recovered_b.terminal),
                         (b_card, 'B 已生成部分', 'cancel'))
        continuation = self.runtime.begin(self.a, continuation=True)
        self.assertTrue(await continuation.commit('A 补充内容'))
        self.assertEqual(body_text(self.fake.cards[a_card]['card']), 'A 完整终稿 END')
        self.assertEqual(len(self.fake.cards), 3)
        self.assertFalse(self.fake.messages)

    async def test_long_text_read_failure_reopen_preserves_parts_and_other_topic(self):
        a = self.runtime.begin(self.a)
        a.emit('snapshot', 'A 预览')
        await a.queue.drain()
        final = ('中文 👩‍💻\n\n| 字段 | 数值 |\n|---|---|\n| 样本 | 37 |\n\n'
                 '```python\nprint(37 * 37)\n```\n') * 900 + '\nA-END 完整尾标'
        self.fake.fail_next('read_text', 'offline')
        self.assertFalse(await a.commit(final))
        first_ids = set(self.fake.messages)
        self.assertEqual(len(first_ids), 1)
        b = self.runtime.begin(self.b)
        self.assertTrue(await b.commit('B 独立结果'))
        await self.reopen()
        await self.runtime.recover_once()
        parts = [m['text'] for m in self.fake.messages.values() if m['route'] == self.a.route]
        self.assertEqual(''.join(parts), final)
        self.assertEqual(self.fake.counts['send_text'], len(parts))
        self.assertTrue(first_ids.issubset(self.fake.messages))
        self.assertTrue(self.runtime.engine.confirmed(a.identity, final))
        self.assertEqual(body_text(self.fake.cards[b.phase.card_id]['card']), 'B 独立结果')
