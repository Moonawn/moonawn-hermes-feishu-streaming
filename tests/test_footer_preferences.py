"""Exercise native display settings and the persisted reply display snapshot."""
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from moonawn_feishu.controls import ControlService
from moonawn_feishu.engine import Engine
from moonawn_feishu.fake_lark import FakeLark
from moonawn_feishu.model import Event, FOOTER_COMPACT, FOOTER_DEFAULT, Identity, Phase, Route
from moonawn_feishu.plugin import adapter_class
from moonawn_feishu.render import body_text, render
from moonawn_feishu.runtime import Runtime
from moonawn_feishu.store import Store
from moonawn_feishu.telemetry import TurnTelemetry


@dataclass
class Source:
    chat_id: str = "chat"
    user_id: str = "owner"
    thread_id: str = "topic"

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        return cls(**data)


def element(elements, name):
    return next(item for item in elements if item.get("element_id") == name)


def card_element(card, name):
    return element(card["body"]["elements"], name)


class FooterControlsTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_settings_follow_topic_owner_and_snapshot_across_restart(self):
        with TemporaryDirectory() as folder:
            home = Path(folder)
            path = home / "delivery.db"
            adapter = adapter_class(object)()
            adapter._moonawn_home = home.resolve()
            adapter._moonawn_profile, adapter._app_id = "profile", "app"
            adapter._is_interactive_operator_authorized = lambda user: True
            adapter.gateway_runner = NS(_session_key_for_source=lambda s: s.thread_id,
                                        _normalize_source_for_session_key=lambda s: s)
            transport = FakeLark()
            source = Source()
            with patch.dict("sys.modules", {
                "gateway.session": NS(SessionSource=Source),
                "gateway.platforms.base": NS(MessageEvent=NS),
                "hermes_constants": NS(get_hermes_home=lambda: home),
            }):
                def admit(inbound, *, continuation=False):
                    scope = adapter._moonawn_scope(source, source.thread_id, inbound, "anchor")
                    return adapter._moonawn.begin(scope, continuation=continuation)

                async def listing(source):
                    return "session", [{"id": "session", "title": "话题"}]

                def restart(store):
                    controls = ControlService(adapter, store, transport)
                    controls.listing = listing
                    adapter._moonawn_controls = controls
                    adapter._moonawn = Runtime(Engine(store, transport))
                    return controls

                def setting(ref, label):
                    settings = card_element(transport.cards[ref.card_id]["card"], "display_settings")
                    buttons = [column["elements"][0] for row in settings["elements"]
                               for column in row.get("columns", [])]
                    return next(b for b in buttons if b["text"]["content"] == "状态栏 · " + label)

                def click(ref, label, user="owner"):
                    action = NS(value=setting(ref, label)["behaviors"][0]["value"])
                    return NS(header=NS(event_id="click", app_id="app"), event=NS(
                        action=action, operator=NS(open_id=user),
                        context=NS(open_chat_id="chat", open_message_id=ref.message_id)))

                store = Store(path)
                try:
                    controls = restart(store)
                    first = admit("first")
                    ref = await controls.show(source, "anchor")
                    self.assertEqual(setting(ref, "完整")["type"], "primary")
                    await controls.callback(click(ref, "精简", user="other"))
                    self.assertEqual(controls.footer(source), FOOTER_DEFAULT)
                    selected = click(ref, "精简")
                    await controls.callback(selected)
                    await controls.callback(selected)
                    self.assertEqual(transport.counts["update"], 1)
                    self.assertEqual(setting(ref, "精简")["type"], "primary")
                    self.assertFalse(first.phase.compact_footer)
                    self.assertTrue(admit("second").phase.compact_footer)
                    for other in (replace(source, thread_id="other"), replace(source, user_id="other"),
                                  replace(source, chat_id="other")):
                        self.assertEqual(controls.footer(other), FOOTER_DEFAULT)
                    adapter._moonawn_profile = "other"
                    self.assertEqual(controls.footer(source), FOOTER_DEFAULT)
                    adapter._moonawn_profile = "profile"
                finally:
                    store.close()

                store = Store(path)
                try:
                    controls = restart(store)
                    self.assertEqual(controls.footer(source), FOOTER_COMPACT)
                    second = admit("second")
                    self.assertTrue(second.phase.compact_footer)
                    await controls.callback(click(ref, "完整"))
                    self.assertEqual(controls.footer(source), FOOTER_DEFAULT)
                    adapter._moonawn.engine.accept(Event(second.identity, "done", 1, "final", "完整答复"))
                    self.assertTrue(admit("second", continuation=True).phase.compact_footer)
                    self.assertFalse(admit("third").phase.compact_footer)
                finally:
                    store.close()


class FooterRenderTests(unittest.TestCase):
    def phase(self, thread="", *, terminal="final", minimal=False, usage=None):
        phase = Phase(Identity(Route("app", "bot", "profile", "chat", thread), "turn"),
                      terminal=terminal, body="**完整正文**")
        phase.header = {"footer": FOOTER_COMPACT} if minimal else {}
        phase.metrics = {"iteration": 2, "model": "fixture-model", "elapsed": 17,
                         "usage": usage, "output_rate": 0.0, "rate_basis": "turn_elapsed"}
        return phase

    def test_default_and_compact_headers_keep_exact_counts_and_same_body(self):
        usage = {"input": 12345, "output": 0, "cache_read": 0, "cache_write": 0}
        for thread in ("", "topic"):
            with self.subTest(thread=thread):
                full, compact = [render(self.phase(thread, minimal=minimal, usage=usage)) for minimal in (False, True)]
                full_title = card_element(full, "metrics")["header"]["title"]["content"]
                footer = card_element(compact, "metrics")
                compact_title = footer["header"]["title"]["content"]
                details = element(footer["elements"], "usage_summary")["content"]
                self.assertEqual(bool(thread), "\n" in full_title)
                self.assertNotIn("\n", compact_title)
                for label in ("fixture-model", "0.00%", "0.0 tok/s"):
                    self.assertIn(label, full_title)
                    self.assertNotIn(label, compact_title)
                    self.assertIn(label, details)
                self.assertIn("Token 12,345", compact_title)
                self.assertEqual(body_text(full), body_text(compact))

    def test_missing_cache_and_zero_input_are_distinct_even_in_partial_snapshots(self):
        for metrics, terminal, expected in (
            ({"input": 200, "output": 0, "cache_write": 0}, "final", "读取 未回报 · 创建 0 · 命中 未回报"),
            ({"input": 200, "output": 0, "cache_read": 0}, "", "读取 0 · 创建 待回报 · 命中 0.00%"),
            ({"input": 0, "output": 0, "cache_read": 0}, "final", "命中 不可计算（输入为 0）"),
            ({"input": 200}, "", "输入 200 · 输出 待回报"),
            (None, "final", "命中 未回报"),
        ):
            with self.subTest(metrics=metrics, terminal=terminal):
                footer = card_element(render(self.phase(terminal=terminal, usage=metrics)), "metrics")
                self.assertIn(expected, element(footer["elements"], "usage_summary")["content"])

    def test_footer_adds_no_top_level_state_fields_for_older_readers(self):
        old = self.phase().encode()
        compact = self.phase(minimal=True).encode()
        self.assertFalse(Phase.decode(old).compact_footer)
        self.assertTrue(Phase.decode(compact).compact_footer)
        self.assertEqual(json.loads(old).keys(), json.loads(compact).keys())

    def test_nullable_native_cache_counter_is_not_reported_as_zero(self):
        agent = NS(session_prompt_tokens=0, session_completion_tokens=0,
                   session_cache_read_tokens=None, session_cache_write_tokens=0)
        meter = TurnTelemetry()
        meter.attach(agent)
        agent.session_prompt_tokens = 200
        agent._last_turn_usage = {"prompt_tokens": 200}
        self.assertNotIn("cache_read", meter.snapshot()["usage"])
        self.assertEqual(meter.snapshot()["usage"]["cache_write"], 0)
