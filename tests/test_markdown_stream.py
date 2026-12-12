from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from moonawn_feishu.engine import Engine
from moonawn_feishu.fake_lark import FakeLark
from moonawn_feishu.model import Event, Identity, Phase, Route, digest
from moonawn_feishu.render import CARD_BYTES, LIVE_TAIL_CHARS, _live_inline, body_text, render
from moonawn_feishu.runtime import Mailbox
from moonawn_feishu.store import Store


IDENTITY = Identity(Route("test-app", "test-bot", "test-profile", "test-chat", "test-thread"), "markdown")


class MarkdownPreviewTests(unittest.TestCase):
    def test_inline_code_and_link_render_until_their_delimiters_close(self):
        frames = (
            ("前缀 `函", "前缀 &#96;函"),
            ("前缀 `函数名` 和 [资", "前缀 `函数名` 和 &#91;资"),
            ("前缀 `函数名` 和 [资料]", "前缀 `函数名` 和 &#91;资料]"),
            ("前缀 `函数名` 和 [资料](https://example.test/(a)",
             "前缀 `函数名` 和 &#91;资料](https://example.test/(a)"),
            ("前缀 `函数名` 和 [资料](https://example.test/(a))",
             "前缀 `函数名` 和 [资料](https://example.test/(a))"),
        )
        for typing in (True, False):
            for source, expected in frames:
                with self.subTest(typing=typing, source=source):
                    self.assertEqual(body_text(render(Phase(IDENTITY, body=source, typing=typing))), expected)

    def test_open_fence_keeps_each_code_line_visible(self):
        prefix = "正文\n\n"
        open_code = "````python\n[未完成链接](url\n```\nprint('新行')"
        self.assertEqual(body_text(render(Phase(IDENTITY, body=prefix + open_code))),
                         prefix + open_code + "\n````")
        closed = prefix + open_code + "\n````\n\n后续 `内容"
        self.assertEqual(body_text(render(Phase(IDENTITY, body=closed))), closed.replace("`内容", "&#96;内容"))

    def test_table_labels_and_incomplete_cells_remain_visible(self):
        header = "| 名称 | 值 |\n"
        partial_rule = header + "| --- | --"
        self.assertEqual(body_text(render(Phase(IDENTITY, body=partial_rule))), partial_rule.replace("|", "&#124;"))
        committed = header + "| --- | :---: |\n| 甲 | 1 |\n"
        for partial in ("| 乙", "| 乙 |", "| 乙 | 新值"):
            with self.subTest(partial=partial):
                self.assertEqual(body_text(render(Phase(IDENTITY, body=committed + partial))),
                                 committed + "\n" + partial.replace("|", "&#124;"))
        complete = committed + "| 乙 | 新值 |"
        self.assertEqual(body_text(render(Phase(IDENTITY, body=complete))), complete)

    def test_long_window_reconstructs_code_and_table_context(self):
        fence = "```python\n" + "print('示例内容')\n" * 1900 + "print('末尾')"
        table_header = "| 名称 | 值 |\n| --- | --- |\n"
        table = table_header + "| 记录 | 值 |\n" * 2500 + "| 最后 | 尾部"
        for source, expected_beginning, expected_tail in (
            (fence, "```python\nprint('示例内容')\n", "print('末尾')\n```"),
            (table, table_header + "| 记录 | 值 |\n", "&#124; 最后 &#124; 尾部"),
        ):
            with self.subTest(expected_beginning=expected_beginning):
                phase = Phase(IDENTITY, body=source)
                card = render(phase)
                body = body_text(card)
                self.assertTrue(body.startswith(expected_beginning), body[:100])
                self.assertTrue(body.endswith(expected_tail), body[-100:])
                self.assertLess(len(json.dumps(card, ensure_ascii=False).encode()), CARD_BYTES)
                self.assertEqual(phase.body, source)
                notice = next(e["content"] for e in card["body"]["elements"] if e.get("element_id") == "long_preview_notice")
                start = int(notice.split("第 ")[1].split(" 字")[0].replace(",", "")) - 1
                self.assertEqual(source[start - 1], "\n")

    def test_wide_window_only_tokenizes_bounded_lines_and_keeps_table_labels(self):
        wide = "[说明](a) `code` " * 31_250
        table = "| 起始 " + wide + " | 右列 |\n| :--- | ---: |\n" + "| 左 | 右 |\n" * 300

        def bounded_inline(line):
            self.assertLessEqual(len(line), LIVE_TAIL_CHARS)
            return _live_inline(line)

        with patch("moonawn_feishu.render._live_inline", side_effect=bounded_inline):
            plain = body_text(render(Phase(IDENTITY, body=wide + "尾部")))
            tabular = body_text(render(Phase(IDENTITY, body=table)))
        self.assertTrue(plain.endswith("尾部"))
        self.assertTrue(tabular.startswith("| 起始 "))
        self.assertIn("… | 右列 |\n| :--- | ---: |\n| 左 | 右 |\n", tabular)


class MarkdownDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "offline.db")
        self.addCleanup(self.store.close)
        self.transport = FakeLark()
        self.engine = Engine(self.store, self.transport)
        self.phase = self.engine.accept(Event(IDENTITY, "begin", 0, "begin"))

    async def frame(self, text, kind="snapshot"):
        seq = self.phase.seq + 1
        self.engine.accept(Event(IDENTITY, str(seq), seq, kind, text))
        await self.engine.sync(IDENTITY.key)
        return self.transport.cards[self.phase.card_id]["card"]

    async def test_live_markdown_keeps_one_card_and_final_bytes(self):
        await self.frame("本文 `逐")
        await self.frame("本文 `逐步")
        self.assertEqual(self.transport.history[-1][0], "update_body")
        live = await self.frame("本文 `逐步` 后写 [链接](https://example.test/")
        self.assertIn("&#91;链接]", body_text(live))
        final = "本文 `逐步` 后写 [链接](https://example.test/a)\n\n```python\nx\n"  # no closing fence
        card = await self.frame(final, "final")
        self.assertEqual(body_text(card), final)
        self.assertEqual(self.phase.content_hash, digest(final))
        self.assertTrue(self.engine.confirmed(IDENTITY, final))
        self.assertEqual((self.transport.counts["create"], self.transport.counts["send_text"], self.phase.seal),
                         (1, 0, "closed"))

    async def test_split_think_tags_cannot_enter_answer_summary_or_cancel(self):
        prefix = "公开引文中的 <think> 标签。\n\n```xml\n<think>公开示例</think>\n```\n"
        thinking = prefix + "<THINKING>非公开思考\n更多内部内容"
        for snapshot in (prefix + "<TH", thinking, thinking + "</think", thinking + "</THINKING>\n公开答复"):
            card = await self.frame(snapshot)
            payload = json.dumps(card, ensure_ascii=False)
            self.assertNotIn("非公开思考", payload)
            self.assertNotIn("更多内部内容", payload)
            self.assertNotIn("<TH", payload)
            self.assertTrue(body_text(card).startswith(prefix))
        self.assertIn("公开答复", body_text(card))
        await self.frame("同一任务的公开下一段\n<思考>非公开思考")
        card = await self.frame("", "cancel")
        self.assertEqual(body_text(card), "同一任务的公开下一段\n")
        self.assertTrue(self.engine.terminal_confirmed(IDENTITY, body_text(card)))

    async def test_authoritative_final_after_private_snapshot_is_lossless(self):
        await self.frame("公开答复\n<reasoning>非公开草稿")
        final = "权威终稿\n例子 ` <reasoning> `\n"
        card = await self.frame(final, "final")
        self.assertEqual(body_text(card).encode(), final.encode())
        self.assertTrue(self.engine.confirmed(IDENTITY, final))

    async def test_reasoning_only_new_segment_keeps_last_public_text_until_cancel(self):
        mailbox = Mailbox()
        mailbox.delta("上个分段的公开文字")
        await self.frame(mailbox.drain()[0])
        mailbox.delta(None)
        for delta in ("<th", "ink>私有片段", "</think>\n"):
            mailbox.delta(delta)
            card = await self.frame(mailbox.drain()[0])
            self.assertEqual(body_text(card), "上个分段的公开文字")
        self.assertEqual(self.transport.counts["update"], 0)
        self.assertEqual(self.transport.counts["update_body"], 0)
        card = await self.frame("", "cancel")
        self.assertEqual(body_text(card), "上个分段的公开文字")
