"""Tests for Hermes 1.0.6 Multiplex isolation, profile identity, native telemetry,
CardKit production protections (300317/200937/200850/540s), and tail-latency convergence.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import types
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from moonawn_feishu.diagnostics import Diagnostics
from moonawn_feishu.engine import Engine, STREAM_RENEW_AGE_SECONDS
from moonawn_feishu.feishu_transport import FeishuTransport, HTTPResult
from moonawn_feishu.identity_profile import resolve_profile_identity, resolve_profile_name
from moonawn_feishu.model import Conflict, Event, Identity, Phase, Route
from moonawn_feishu.render import render
from moonawn_feishu.store import Store
from moonawn_feishu.telemetry import TurnTelemetry
from moonawn_feishu.tool_display import native_action, native_preview
from moonawn_feishu.transport import RateLimited, Ref, StreamSessionExpired


class _SyntheticCardWire:
    def __init__(self):
        self.calls = []
        self.server_seq = 0
        self.next_code = None
        self.fail_settings_404 = False
        self.last_card = None

    async def request(self, method, path, body=None):
        self.calls.append((method, path, deepcopy(body)))
        if self.next_code is not None:
            code = self.next_code
            self.next_code = None
            return HTTPResult(400, {"code": code})
        if self.fail_settings_404 and path.endswith("/settings"):
            return HTTPResult(404, {"code": 404})
        if path.endswith("/cards") and method == "POST":
            self.last_card = json.loads(body["data"])
            return HTTPResult(200, {"code": 0, "data": {"card_id": "card_1"}})
        if "/im/v1/messages" in path and method == "POST":
            return HTTPResult(200, {"code": 0, "data": {"message_id": "om_1", "chat_id": "oc_1"}})
        if "/cards/" in path and body and "sequence" in body:
            if body["sequence"] <= self.server_seq:
                return HTTPResult(400, {"code": 300317})
            self.server_seq = body["sequence"]
            if "card" in body:
                self.last_card = json.loads(body["card"]["data"])
            return HTTPResult(200, {"code": 0, "data": {}})
        return HTTPResult(200, {"code": 0, "data": {}})


class IdentityAndDelegationTests(unittest.TestCase):
    def test_profile_name_and_identity_defaults_preserve_backward_compat(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            default_home = root / ".hermes"
            work_home = root / ".hermes" / "profiles" / "work"
            self.assertEqual(resolve_profile_name(default_home), "default")
            self.assertEqual(resolve_profile_name(work_home), "work")

            default_id = resolve_profile_identity("default", home_path=default_home, env={})
            self.assertEqual(default_id, {"profile_name": "default", "identity_label": "", "default_style": ""})

            work_id = resolve_profile_identity("work", home_path=work_home, env={})
            self.assertEqual(work_id["profile_name"], "work")
            self.assertEqual(work_id["identity_label"], "work")
            self.assertEqual(work_id["default_style"], "dust")

    def test_identity_file_and_secret_sanitization(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "profiles" / "work"
            cfg = home / "moonawn-feishu" / "identity.json"
            cfg.parent.mkdir(parents=True)
            cfg.write_text(json.dumps({"label": "工作子体", "default_style": "atlas"}), encoding="utf-8")
            ident = resolve_profile_identity("work", home_path=home, env={})
            self.assertEqual(ident["identity_label"], "工作子体")
            self.assertEqual(ident["default_style"], "atlas")

            # Secret-looking labels must be stripped/ignored.
            bad = resolve_profile_identity("default", env={"MOONAWN_FEISHU_IDENTITY_LABEL": "sk-secret123456"})
            self.assertEqual(bad["identity_label"], "")

    def test_identity_header_renders_for_child_profile(self):
        route = Route("app_w", "app_w", "prof_work", "oc_work")
        phase = Phase(Identity(route, "turn-1"))
        phase.header = {"style": "starflow", "edition": "dust", "identity_label": "工作子体", "title": "日程"}
        phase.body = "已完成检查"
        card = render(phase)
        header_md = card["body"]["elements"][0]["columns"][0]["elements"][0]["content"]
        self.assertIn("**工作子体**", header_md)
        self.assertIn("日程", header_md)

    def test_delegate_task_preview_hides_private_prompt(self):
        preview = native_preview("delegate_task", {
            "profile": "work",
            "role": "Work Assistant",
            "prompt": "PRIVATE_SECRET_DO_NOT_LEAK sk-abc123456789",
        })
        self.assertIn("Delegate work", preview)
        self.assertIn("Work Assistant", preview)
        self.assertNotIn("PRIVATE_SECRET", preview)
        self.assertNotIn("sk-abc", preview)
        self.assertEqual(native_action("delegate_task"), "委派子体")

    def test_transient_banner_stops_and_collapses_image_on_terminal(self):
        route = Route("app_1", "app_1", "prof_1", "oc_1")
        phase = Phase(Identity(route, "turn-banner"))
        phase.header = {
            "style": "starflow", "edition": "veil",
            "identity_label": "月芒", "locale": "en", "transient_banner": True,
            "png": "img_still", "gif": "img_wait", "tool": "img_tool", "write": "img_write",
        }
        phase.body = ""
        # While thinking/running: banner image is present.
        live_card = render(phase)
        self.assertIn("img_wait", json.dumps(live_card, ensure_ascii=False))
        # Once terminal: banner image is removed and replaced with minimal 1-line identity bar.
        phase.terminal = "final"
        phase.body = "All good."
        done_card = render(phase)
        header_json = json.dumps(done_card["body"]["elements"][0], ensure_ascii=False)
        self.assertNotIn('"tag": "img"', header_json)
        self.assertNotIn("img_still", header_json)
        self.assertIn("**月芒**", header_json)

    def test_studio_dual_state_header_transitions_from_gif_to_settled_done_badge(self):
        route = Route("app_1", "app_1", "prof_1", "oc_1")
        phase = Phase(Identity(route, "turn-studio"))
        phase.header = {
            "style": "starflow", "edition": "veil",
            "identity_label": "月芒", "locale": "en", "header_mode": "studio",
            "png": "img_still", "gif": "img_wait", "tool": "img_tool", "write": "img_write",
        }
        phase.body = ""
        # Live thinking: animated GIF + blue Thinking tag, live telemetry stays column_set-free.
        live_card = render(phase)
        live_hdr = json.dumps(live_card["body"]["elements"][0], ensure_ascii=False)
        self.assertIn("img_wait", live_hdr)
        self.assertIn("Thinking", live_hdr)
        live_metrics = json.dumps(live_card["body"]["elements"][-1], ensure_ascii=False)
        self.assertNotIn('"column_set"', live_metrics)

        # Completed: settled still PNG + green ✓ Done badge + elapsed duration + 3-column KPI grid.
        phase.terminal = "final"
        phase.body = "All good."
        phase.metrics = {
            "elapsed": 65, "elapsed_s": 65.2, "iteration": 6, "session_tag": "1130F5",
            "model": "gpt-6.3-astra", "output_rate": 17.7, "rate_basis": "turn_elapsed",
            "api_calls": 6, "tools_started": 13, "tools_done": 13, "cache_warm_s": 1750,
            "request_context": {"input": 155402, "limit": 272000}, "reasoning_effort": "high",
            "usage": {"input": 896471, "output": 1153, "cache_read": 873022, "cache_write": 0, "reasoning": 11},
        }
        done_card = render(phase)
        done_hdr = json.dumps(done_card["body"]["elements"][0], ensure_ascii=False)
        self.assertIn("img_still", done_hdr)
        self.assertIn("✓ Done", done_hdr)
        self.assertIn("**月芒**", done_hdr)
        self.assertIn("1m05s", done_hdr)
        done_metrics = json.dumps(done_card["body"]["elements"][-1], ensure_ascii=False)
        self.assertIn('"column_set"', done_metrics)
        self.assertIn("CONTEXT", done_metrics)
        self.assertIn("CACHE", done_metrics)
        self.assertIn("TOKENS", done_metrics)

    def test_english_visual_kpi_dashboard_replaces_chinese_chrome(self):
        route = Route("app_1", "app_1", "prof_1", "oc_1")
        phase = Phase(Identity(route, "turn-en"))
        phase.header = {"style": "starflow", "edition": "veil", "identity_label": "月芒", "locale": "en", "transient_banner": True}
        phase.terminal = "final"
        phase.body = "Done."
        phase.tools = {"t1": {"label": "execute_code", "state": "done", "iteration": 1, "elapsed": 2.4}}
        phase.metrics = {
            "elapsed": 12, "elapsed_s": 12.3, "iteration": 2, "session_tag": "1130F5",
            "model": "gpt-6.3-astra", "output_rate": 18.5, "rate_basis": "turn_elapsed",
            "api_calls": 2, "tools_started": 1, "tools_done": 1, "cache_warm_s": 1750,
            "request_context": {"input": 155402, "limit": 272000}, "reasoning_effort": "high",
            "usage": {"input": 896471, "output": 1153, "cache_read": 873022, "cache_write": 0, "reasoning": 11},
            "timeline": [{"iteration": 1, "model_elapsed": 4.2, "model_active": False, "tools_started": 1, "tools_done": 1, "ended": True}],
        }
        card = render(phase)
        text = json.dumps(card, ensure_ascii=False)
        self.assertIn("Done", text)
        self.assertIn("Loop", text)
        self.assertIn("CONTEXT", text)
        self.assertIn("CACHE", text)
        self.assertIn("TOKENS", text)
        self.assertIn("█", text)
        self.assertIn("warm 29m", text)
        self.assertNotIn("用量", text)
        self.assertNotIn("缓存热态", text)
        self.assertNotIn("最近输入", text)

    def test_projection_matches_reasoning_fence_and_emoji_lead_before_list(self):
        from moonawn_feishu.render import feishu_markdown_projection
        source = (
            "💭 **推理：**\n```\n**Checking PATCH vs PUT**\n```\n\n"
            "后台看，流式已经恢复了。✅\n\n"
            "- 模型正在正常流式输出。\n"
            "- 飞书卡片连续更新成功。\n\n"
            "下一段提问。"
        )
        projected = feishu_markdown_projection(source)
        self.assertIn("💭 **推理：**```", projected)
        self.assertIn("后台看，流式已经恢复了。✅\n- 模型正在正常流式输出。", projected)
        # Ordinary paragraph-to-paragraph spacing must remain untouched.
        self.assertIn("飞书卡片连续更新成功。\n下一段提问。", projected)


class V106TelemetryTests(unittest.TestCase):
    def test_v106_usage_stats_fields_flow_into_snapshot_and_render(self):
        fake_mod = types.ModuleType("gateway.session_usage")
        fake_mod.usage_stats = lambda agent: {
            "fallback_model": "deepseek-flash",
            "prompt_cache_warm_until": 10_000_000_000.0,
            "plan_gauge": {"five_hour": {"used_percent": 32}, "weekly": {"used_percent": 68}},
        }
        prev_gateway = sys.modules.get("gateway")
        prev_usage = sys.modules.get("gateway.session_usage")
        gw_pkg = prev_gateway or types.ModuleType("gateway")
        sys.modules["gateway"] = gw_pkg
        sys.modules["gateway.session_usage"] = fake_mod
        try:
            class _Agent:
                session_id = "sess_1"
                provider = "openai-codex"
                model = "gpt-6.3-astra"
                session_prompt_tokens = 1000
                session_completion_tokens = 200
                session_cache_read_tokens = 800
                session_cache_write_tokens = 0
                session_reasoning_tokens = 20
                session_api_calls = 1
                _last_turn_usage = {"prompt_tokens": 1000}

            tel = TurnTelemetry()
            tel.attach(_Agent())
            _Agent.session_prompt_tokens = 2500
            _Agent.session_completion_tokens = 500
            _Agent.session_cache_read_tokens = 2000
            _Agent._last_turn_usage = {"prompt_tokens": 1500}
            snap = tel.snapshot()
            self.assertEqual(snap.get("fallback_model"), "deepseek-flash")
            self.assertGreater(snap.get("cache_warm_s", 0), 0)
            self.assertEqual(snap.get("plan_gauge"), "5h 32% · 周 68%")

            phase = Phase(Identity(Route("a", "a", "p", "c"), "t1"))
            phase.metrics = snap
            phase.body = "ok"
            card = render(phase)
            rendered = json.dumps(card, ensure_ascii=False)
            self.assertIn("降级 deepseek-flash", rendered)
            self.assertIn("缓存热态", rendered)
            self.assertIn("额度 5h 32% · 周 68%", rendered)
        finally:
            if prev_usage is None:
                sys.modules.pop("gateway.session_usage", None)
            else:
                sys.modules["gateway.session_usage"] = prev_usage
            if prev_gateway is None:
                sys.modules.pop("gateway", None)


class CardKitProtectionsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "delivery.db")
        self.route = Route("app1", "app1", "prof1", "oc_1")
        self.wire = _SyntheticCardWire()
        self.transport = FeishuTransport(self.store, self.wire, tenant="app1", bot="app1", profile="prof1", send_interval=0)

    async def asyncTearDown(self):
        self.store.close()
        self.tmp.cleanup()

    async def test_300317_sequence_conflict_auto_heals_by_skipping_ahead(self):
        ref = await self.transport.create(self.route, {"schema": "2.0", "config": {}, "body": {"elements": []}}, "k1")
        # Server moved ahead to sequence 2 out-of-band.
        self.wire.server_seq = 2
        healed = await self.transport.update_body(self.route, ref, "hello", 1)
        self.assertEqual(healed, 3)
        self.assertEqual(self.wire.server_seq, 3)

    async def test_200937_card_rate_limit_backs_off_progressively_and_resets(self):
        ref = await self.transport.create(self.route, {"schema": "2.0", "config": {}, "body": {"elements": []}}, "k2")
        delays = []
        for expected_seq in (1, 2, 3):
            self.wire.next_code = 200937
            with self.assertRaises(RateLimited) as ctx:
                await self.transport.update_body(self.route, ref, "hello", expected_seq)
            self.assertEqual(ctx.exception.scope, "card")
            delays.append(ctx.exception.retry_after)
        self.assertEqual(delays, [1.0, 3.0, 6.0])
        # A successful write resets per-card backoff counter.
        await self.transport.update_body(self.route, ref, "hello", 4)
        self.wire.next_code = 200937
        with self.assertRaises(RateLimited) as ctx:
            await self.transport.update_body(self.route, ref, "hello2", 5)
        self.assertEqual(ctx.exception.retry_after, 1.0)

    async def test_close_falls_back_to_full_card_put_when_settings_returns_404(self):
        ref = await self.transport.create(self.route, {"schema": "2.0", "config": {"streaming_mode": True}, "body": {"elements": []}}, "k3")
        self.wire.fail_settings_404 = True
        seq = await self.transport.close(self.route, ref, 1, card={"schema": "2.0", "config": {"streaming_mode": True}, "body": {"elements": []}})
        self.assertEqual(seq, 2)
        self.assertFalse(self.wire.last_card["config"]["streaming_mode"])
        self.assertIsNotNone(self.store.operation("sealed:" + ref.card_id))

    async def test_540s_proactive_renewal_and_200850_self_heal_in_engine(self):
        now = [1000.0]
        engine = Engine(self.store, self.transport, clock=lambda: now[0])
        ident = Identity(self.route, "long-turn")
        engine.accept(Event(ident, "e0", 0, "begin"))
        engine.accept(Event(ident, "e1", 1, "snapshot", "第一段"))
        p = await engine.sync(ident.key)
        self.assertEqual(p.card_created_at, 1000.0)

        # Advance past 540s proactive renewal threshold.
        now[0] = 1000.0 + STREAM_RENEW_AGE_SECONDS + 5.0
        engine.accept(Event(ident, "e2", 2, "snapshot", "第一段\n第二段"))
        p = await engine.sync(ident.key)
        self.assertEqual(p.diagnostic, "stream_session_renewed")
        self.assertEqual(p.stream_reopened_at, now[0])

        # Simulate unexpected 200850 mid-stream -> engine auto-reopens instead of attention.
        now[0] += 10.0
        self.wire.next_code = 200850
        engine.accept(Event(ident, "e3", 3, "snapshot", "第一段\n第二段\n第三段"))
        p = await engine.sync(ident.key)
        self.assertEqual(p.diagnostic, "stream_session_reopened_after_200850")
        self.assertNotEqual(p.delivery, "attention")


class TailLatencyAndStoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_store_uses_wal_normal_and_supports_online_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "delivery.db"
            store = Store(db_path)
            try:
                mode = store.db.execute("PRAGMA journal_mode").fetchone()[0]
                sync = store.db.execute("PRAGMA synchronous").fetchone()[0]
                busy = store.db.execute("PRAGMA busy_timeout").fetchone()[0]
                self.assertEqual(mode.lower(), "wal")
                self.assertEqual(sync, 1)  # NORMAL
                self.assertEqual(busy, 5000)

                store.save_operation("k", {"state": "done"})
                backup_path = Path(tmp) / "backup.db"
                store.backup(backup_path)
                conn = sqlite3.connect(backup_path)
                try:
                    row = conn.execute("SELECT state FROM operations WHERE key='k'").fetchone()
                    self.assertEqual(json.loads(row[0])["state"], "done")
                finally:
                    conn.close()
            finally:
                store.close()

    async def test_diagnostics_skips_idle_disk_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            health = Path(tmp) / "health.json"
            writes = [0]
            diag = Diagnostics(health, lambda: {}, interval=0.02)
            orig = diag._write_snapshot

            def counting_write(data):
                writes[0] += 1
                return orig(data)

            diag._write_snapshot = counting_write
            diag.start()
            await asyncio.sleep(0.09)
            # Only the initial dirty snapshot should have been written while idle.
            self.assertEqual(writes[0], 1)
            self.assertGreaterEqual(diag.idle_writes_skipped, 1)
            diag.record("api_update", 0.01)
            await asyncio.sleep(0.05)
            self.assertGreaterEqual(writes[0], 2)
            await diag.close()


class MultiplexRegistrationTests(unittest.TestCase):
    def test_second_profile_register_shares_hooks_and_registers_scoped_platform(self):
        from moonawn_feishu import plugin as plugin_mod

        class _ManagedFactory:
            _moonawn_managed = True

        class _Registry:
            def __init__(self):
                self.entries = {}
            def get(self, name):
                return self.entries.get(name)

        class _FakeTurnMixin:
            pass

        reg = _Registry()
        fake_reg_mod = types.ModuleType("gateway.platform_registry")
        fake_reg_mod.platform_registry = reg
        fake_turn_mod = types.ModuleType("gateway.run_turn")
        fake_turn_mod.GatewayTurnMixin = _FakeTurnMixin

        prev_gw = sys.modules.get("gateway")
        prev_reg = sys.modules.get("gateway.platform_registry")
        prev_turn = sys.modules.get("gateway.run_turn")
        sys.modules["gateway"] = prev_gw or types.ModuleType("gateway")
        sys.modules["gateway.platform_registry"] = fake_reg_mod
        sys.modules["gateway.run_turn"] = fake_turn_mod

        torn_down = [0]
        registered_factories = []

        def _fake_register_feishu(rctx):
            rctx.register_platform(name="feishu", adapter_factory=object)

        _FakeTurnMixin._moonawn_multiplex_state = {
            "refs": 1,
            "adapter_cls": _ManagedFactory,
            "register_feishu": _fake_register_feishu,
            "undo": lambda: torn_down.__setitem__(0, torn_down[0] + 1),
        }
        unloads = []

        class _Ctx:
            def on_unload(self, fn):
                unloads.append(fn)
            def register_platform(self, **kwargs):
                registered_factories.append(kwargs["adapter_factory"])
                reg.entries[kwargs["name"]] = types.SimpleNamespace(adapter_factory=kwargs["adapter_factory"])

        try:
            # Second profile (e.g. work) has no scoped "feishu" entry yet:
            # it must reuse _ManagedFactory, register into its own scope, and NOT double-wrap hooks.
            plugin_mod.register(_Ctx())
            self.assertEqual(_FakeTurnMixin._moonawn_multiplex_state["refs"], 2)
            self.assertEqual(registered_factories, [_ManagedFactory])
            self.assertEqual(len(unloads), 1)
            # First unload only decrements refcount; hooks stay active for the remaining profile.
            unloads[0]()
            self.assertEqual(_FakeTurnMixin._moonawn_multiplex_state["refs"], 1)
            self.assertEqual(torn_down[0], 0)
            # Final unload tears down shared hooks cleanly.
            unloads[0]()
            self.assertEqual(_FakeTurnMixin._moonawn_multiplex_state["refs"], 0)
            self.assertEqual(torn_down[0], 1)
        finally:
            if prev_reg is None:
                sys.modules.pop("gateway.platform_registry", None)
            else:
                sys.modules["gateway.platform_registry"] = prev_reg
            if prev_turn is None:
                sys.modules.pop("gateway.run_turn", None)
            else:
                sys.modules["gateway.run_turn"] = prev_turn
            if prev_gw is None:
                sys.modules.pop("gateway", None)


    def test_record_delivery_obligation_accepts_v106_routing_metadata(self):
        from moonawn_feishu.plugin import adapter_class

        forwarded = []

        class _Base:
            async def _record_delivery_obligation(
                self, event, session_key, text_content, delivery_adapter, is_ephemeral_response,
                routing_metadata=None,
            ):
                forwarded.append(routing_metadata)
                return "ob_1"

        sub_cls = adapter_class(_Base)
        inst = sub_cls.__new__(sub_cls)
        inst._moonawn = None
        ev = types.SimpleNamespace(message_id="om_1", source=types.SimpleNamespace(chat_id="oc_1"))
        res = asyncio.run(inst._record_delivery_obligation(
            ev, "sk_1", "hi", inst, False, routing_metadata={"thread_id": "omt_1"},
        ))
        self.assertEqual(res, "ob_1")
        self.assertEqual(forwarded, [{"thread_id": "omt_1"}])


class StreamResilienceRegressionTests(unittest.TestCase):
    def test_closed_store_during_midturn_disconnect_never_crashes_telemetry_or_history(self):
        from moonawn_feishu.telemetry import DurationHistory, TurnTelemetry
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "delivery.db")
            history = DurationHistory(store, "ns")
            self.assertFalse(store.closed)
            store.close()
            self.assertTrue(store.closed)
            # Idempotent second close and safe reads/writes after teardown
            store.close()
            self.assertEqual(history.samples("openai/gpt", []), [])
            self.assertFalse(history.record("r1", "openai/gpt", [], 12.0))
            tel = TurnTelemetry(history, "turn-1")
            snap = tel.snapshot()
            self.assertEqual(snap["eta"]["state"], "cold")

    def test_feishu_card_content_equivalent_accepts_blockquote_table_hr_layout_and_rejects_mutations(self):
        from moonawn_feishu.render import feishu_card_content_equivalent
        expected = (
            "## 一、核心对比\n\n"
            "| 维度 | 直播 IP | 达人 IP |\n"
            "|---|---|---|\n"
            "| 核心 | 转化 | 审美 |\n\n"
            "> 这是一段引用说明。\n\n"
            "---\n\n"
            "```python\n"
            "def f():\n"
            "    return 42\n"
            "```\n\n"
            "- 第一条\n"
            "- 第二条"
        )
        # Simulated Feishu CardKit AST round-trip: stretched table rule, <hr>,
        # shifted blank lines around > blockquote, and doubled code newlines.
        observed_ok = (
            "\n## 一、核心对比\n\n"
            "| 维度 | 直播 IP | 达人 IP |\n"
            "| -------- | -------- | -------- |\n"
            "| 核心 | 转化 | 审美 |\n"
            "> 这是一段引用说明。\n"
            "<hr>\n"
            "```python\n"
            "def f():\n\n"
            "    return 42\n\n"
            "```\n"
            "- 第一条\n"
            "- 第二条\n"
        )
        self.assertTrue(feishu_card_content_equivalent(observed_ok, expected))
        # Any mutated cell, dropped char, or changed code MUST still fail!
        self.assertFalse(feishu_card_content_equivalent(observed_ok.replace("审美", "流量"), expected))
        self.assertFalse(feishu_card_content_equivalent(observed_ok.replace("42", "43"), expected))
        self.assertFalse(feishu_card_content_equivalent(observed_ok.replace("- 第二条", ""), expected))

    def test_synthetic_non_feishu_reply_to_is_sanitized_on_native_send_only(self):
        from moonawn_feishu.plugin import _is_synthetic_reply_id, adapter_class

        synthetic_hex = "a1b2c3d4" * 4
        valid_id = "om" + "_123"
        self.assertTrue(_is_synthetic_reply_id(synthetic_hex))
        self.assertFalse(_is_synthetic_reply_id(valid_id))
        self.assertFalse(_is_synthetic_reply_id("anchor-1"))

        seen = []

        class _Base:
            async def send(self, chat_id, content, reply_to=None, metadata=None):
                seen.append((chat_id, reply_to, metadata))
                return "sent"

        sub_cls = adapter_class(_Base)
        inst = sub_cls.__new__(sub_cls)
        inst._moonawn = None

        # Non-thread send with synthetic 32-hex reply_to drops reply_to
        asyncio.run(inst.send("oc_1", "hello", reply_to=synthetic_hex, metadata={}))
        # Legitimate Feishu message ID is preserved
        asyncio.run(inst.send("oc_1", "hello", reply_to=valid_id, metadata={}))
        # Thread send keeps anchor untouched so it never escapes its topic
        asyncio.run(inst.send("oc_1", "hello", reply_to=synthetic_hex, metadata={"thread_id": "omt_1"}))

        self.assertEqual(seen[0][1], None)
        self.assertEqual(seen[1][1], valid_id)
        self.assertEqual(seen[2][1], synthetic_hex)

    def test_child_agent_role_badge_and_group_recipient_distinction(self):
        from moonawn_feishu.identity_profile import resolve_profile_identity, resolve_recipient_identity
        from moonawn_feishu.render import body_text, render

        # Child profile automatically receives Subagent role badge in en locale
        child_id = resolve_profile_identity("work", env={"MOONAWN_FEISHU_LOCALE": "en"})
        self.assertEqual(child_id["identity_label"], "work")
        self.assertEqual(child_id["default_style"], "dust")
        self.assertEqual(child_id["role_badge"], "Subagent")
        self.assertEqual(child_id["role_color"], "blue")

        # Group chat owner vs member vs DM suppression vs raw platform ID rejection
        owner_src = types.SimpleNamespace(chat_type="group", user_id="admin-1", user_id_alt="", user_name="安月")
        member_src = types.SimpleNamespace(chat_type="group", user_id="user-2", user_id_alt="", user_name="Alice")
        dm_src = types.SimpleNamespace(chat_type="dm", user_id="admin-1", user_id_alt="", user_name="安月")
        raw_id_src = types.SimpleNamespace(chat_type="group", user_id="user-3", user_id_alt="", user_name="ou" + "_secret999")

        owner_rec = resolve_recipient_identity(owner_src, admin_ids={"admin-1"}, show_recipient="group")
        member_rec = resolve_recipient_identity(member_src, admin_ids={"admin-1"}, show_recipient="group")
        dm_rec = resolve_recipient_identity(dm_src, admin_ids={"admin-1"}, show_recipient="group")
        raw_rec = resolve_recipient_identity(raw_id_src, admin_ids={"admin-1"}, show_recipient="group")

        self.assertEqual(owner_rec, {"recipient_name": "安月", "recipient_role": "owner", "chat_type": "group"})
        self.assertEqual(member_rec, {"recipient_name": "Alice", "recipient_role": "member", "chat_type": "group"})
        self.assertEqual(dm_rec, {})
        self.assertEqual(raw_rec, {})

        # Render child card in group chat replying to owner: header has Subagent tag,
        # recipient element is separate from answer, and body_text stays 100% pure.
        phase = Phase(Identity(Route("a", "a", "work", "c"), "t-child-owner"))
        phase.header = {
            "style": "starflow",
            "edition": "dust",
            "header_mode": "studio",
            "locale": "en",
            "identity_label": "Work",
            "role_badge": "Subagent",
            "role_color": "blue",
            "png": "img_still",
            **owner_rec,
        }
        phase.body = "Done with report."
        phase.terminal = "final"
        phase.metrics = {"elapsed_s": 4.2, "iteration": 1}
        card = render(phase)
        self.assertEqual(body_text(card), "Done with report.")
        els = card["body"]["elements"]
        status_json = json.dumps(els[0], ensure_ascii=False)
        self.assertIn("Work", status_json)
        self.assertIn("Subagent", status_json)
        recipient_el = next((e for e in els if e.get("element_id") == "recipient"), None)
        self.assertIsNotNone(recipient_el)
        self.assertIn("安月", recipient_el["content"])
        self.assertIn("Owner", recipient_el["content"])

        # Delegating state on main profile highlights target child profile
        del_phase = Phase(Identity(Route("a", "a", "default", "c"), "t-delegate"))
        del_phase.header = {
            "style": "starflow",
            "edition": "veil",
            "header_mode": "studio",
            "locale": "en",
            "identity_label": "月芒",
            "gif": "img_gif",
            **member_rec,
        }
        del_phase.tools = {
            "call-del": {
                "label": "delegate_task",
                "state": "running",
                "data": {"preview": "↳ Delegate work"},
            }
        }
        del_card = render(del_phase)
        del_header_json = json.dumps(del_card["body"]["elements"][0], ensure_ascii=False)
        self.assertIn("Delegating", del_header_json)
        self.assertIn("→ work", del_header_json)
        rec_member_el = next((e for e in del_card["body"]["elements"] if e.get("element_id") == "recipient"), None)
        self.assertIsNotNone(rec_member_el)
        self.assertIn("Alice", rec_member_el["content"])
        self.assertIn("Member", rec_member_el["content"])


if __name__ == "__main__":
    unittest.main()
