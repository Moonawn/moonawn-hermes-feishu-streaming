import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from moonawn_feishu.activity_asset import prepare_galaxy, prepare_masthead, prepare_ripple, ripple_bytes
from moonawn_feishu.model import Phase, Identity, Route
from moonawn_feishu.render import render, fingerprint
from moonawn_feishu.store import Store
from moonawn_feishu.telemetry import TurnTelemetry

class ActivityTests(unittest.TestCase):
    def test_single_call_expansion_adds_facts_without_repeating_summary(self):
        p=self.phase()
        p.tools={'a':{'label':'terminal','action':'Running','preview':'核对 37 × 37',
                      'state':'done','iteration':3,'elapsed':2,'outcome':'已完成'}}
        p.metrics={'iteration':3,'timeline':[{'iteration':3,'model_elapsed':1,'tools_started':1,'tools_done':1}]}
        panel=next(r for r in render(p)['body']['elements'][-1]['elements'] if r.get('element_id')=='loop_3')
        self.assertIn('terminal 2.0s',panel['header']['title']['content'])
        details=json.dumps(panel['elements'],ensure_ascii=False)
        self.assertIn('核对 37 × 37',details)
        self.assertNotIn('terminal',details)
        self.assertNotIn('Running',details)
        self.assertNotIn('已完成',details)

    def test_progress_is_bounded_separate_from_answer_and_absent_at_terminal(self):
        p=self.phase();p.body='完整正文'
        p.metrics['progress']='正在检查 /Users/private/file token=example-secret ' + '甲'*500
        card=render(p)
        self.assertEqual(next(e for e in card['body']['elements'] if e.get('element_id')=='answer')['content'],'完整正文')
        progress=card['body']['elements'][-1]['elements'][0]['content']
        self.assertLess(len(progress),240)
        self.assertNotIn('example-secret',progress)
        self.assertNotIn('/Users/',progress)
        p.terminal='final'
        self.assertNotIn('正在检查',json.dumps(render(p),ensure_ascii=False))

    def phase(self):
        p=Phase(Identity(Route('app','app','profile','chat'),'turn'))
        p.metrics={'iteration':3}
        return p

    def test_animation_follows_execution_and_motion_preference(self):
        p=self.phase()
        def live():
            card = render(p, ripple_key="img_fixture", masthead_key="img_engraving")
            return next((e for e in card["body"]["elements"] if e.get("element_id") == "stream_state"), None)
        self.assertEqual(live()["icon"]["img_key"], "img_fixture")
        self.assertIn("等待首段回复", live()["content"])
        p.body = "第一段"
        self.assertEqual(live()["icon"]["img_key"], "img_fixture")
        self.assertIn("等待后续输出", live()["content"])
        p.tools["t"] = {"label": "read_file", "state": "running"}
        self.assertIn("read&#95;file", live()["content"])
        p.metrics["waiting"] = True
        self.assertNotIn("icon", live())
        self.assertIn("等待你的确认", live()["content"])
        p.metrics["waiting"] = False
        self.assertIn("icon", live())
        p.activity_motion = False
        self.assertNotIn("icon", live())
        self.assertIn("执行中", live()["content"])
        p.status = "waiting"
        self.assertIn("等待你的选择", live()["content"])
        for attr,value in [('terminal','final'),('terminal','cancel'),('terminal','error'),('seal','closed')]:
            p=self.phase();setattr(p,attr,value)
            self.assertIsNone(live())
        p=self.phase()
        self.assertEqual(fingerprint(render(p)),fingerprint(render(p)))

    def test_instant_body_and_gif_are_independent_and_persisted(self):
        for typing in (True, False):
            for motion in (True, False):
                with self.subTest(typing=typing, motion=motion):
                    p=self.phase();p.typing=typing;p.activity_motion=motion;p.body='原始正文'
                    restored=Phase.decode(p.encode())
                    card=render(restored,ripple_key='img_fixture')
                    self.assertEqual(card['config']['streaming_mode'],typing)
                    body=card['body']['elements']
                    answer=next(e for e in body if e.get('element_id')=='answer')
                    live=next(e for e in body if e.get('element_id')=='stream_state')
                    self.assertEqual(body.index(live),body.index(answer)+1)
                    self.assertEqual('icon' in live,motion)
                    self.assertEqual(answer['content'],'原始正文')
                    self.assertNotIn('icon',render(restored)['body']['elements'][body.index(live)])

    def test_header_and_signal_animate_only_during_generation(self):
        p = self.phase()
        p.body = "第一段"
        def artwork(animated_key="img_galaxy", still_key="img_still"):
            elements = render(p, ripple_key="img_signal", masthead_key=still_key, galaxy_key=animated_key)["body"]["elements"]
            images = [item["img_key"] for column in elements[0]["columns"] for item in column["elements"] if item["tag"] == "img"]
            live = next((row for row in elements if row.get("element_id") == "stream_state"), {})
            return images, "icon" in live

        self.assertEqual(artwork(), (["img_galaxy"], True))
        self.assertEqual(artwork(animated_key=""), (["img_still"], True))
        p.tools["x"] = {"state": "running", "label": "read_file"}
        self.assertEqual(artwork(), (["img_galaxy"], True))
        p.metrics["waiting"] = True
        self.assertEqual(artwork(), (["img_still"], False))
        p.metrics["waiting"] = False
        self.assertEqual(artwork(), (["img_galaxy"], True))
        p.status = "waiting"
        self.assertEqual(artwork(), (["img_still"], False))
        p.status = "working"
        for terminal in ("final", "cancel", "error"):
            for seal in ("open", "unknown", "closed"):
                p.terminal, p.seal = terminal, seal
                self.assertEqual(artwork(), (["img_still"], False))
                self.assertEqual(artwork(still_key=""), ([], False))
        for seal in ("unknown", "closed"):
            p.terminal, p.seal = "", seal
            self.assertEqual(artwork(), (["img_still"], False))
        p.terminal, p.seal, p.activity_motion = "", "open", False
        self.assertEqual(artwork(), (["img_still"], False))
        self.assertEqual(artwork(still_key=""), ([], False))
        p = self.phase()
        p.body, p.terminal, p.metrics = "一句短答", "final", {"iteration": 1}
        self.assertEqual(artwork(), ([], False))

    def test_badge_tracks_native_events_before_and_after_text(self):
        from moonawn_feishu.model import Event
        from moonawn_feishu.render import structure_fingerprint

        p = self.phase()
        def emit(kind, text="", **fields):
            seq = p.seq + 1
            p.apply(Event(p.identity, str(seq), seq, kind, text, **fields))
            return render(p, galaxy_key="sky", masthead_key="still")

        def badge(card):
            return card["body"]["elements"][0]["columns"][-1]["elements"][0]["content"]

        def signal(card):
            return next(e["content"] for e in card["body"]["elements"] if e.get("element_id") == "stream_state")

        self.assertIn("待首字", badge(emit("begin")))
        running = emit("tool", "web_search", tool_id="1", tool_state="running")
        self.assertIn("调用中", badge(running))
        self.assertIn("web&#95;search", signal(running))
        second = emit("tool", "read_file", tool_id="2", tool_state="running")
        self.assertIn("并行 2 项", signal(second))
        self.assertIn("read&#95;file", signal(second))
        self.assertIn("调用中", badge(emit("snapshot", "部分结果")))
        self.assertIn("待选择", badge(emit("status", "waiting")))
        self.assertIn("待确认", badge(emit("metrics", data={"waiting": True})))
        emit("metrics", data={})
        emit("status", "working")
        emit("tool", "web_search", tool_id="1", tool_state="done")
        resumed = emit("tool", "read_file", tool_id="2", tool_state="failed")
        self.assertIn("回复中", badge(resumed))
        self.assertIn("部分结果", str(resumed))
        # Further text can stream through the existing element-only write.
        more = emit("snapshot", "部分结果及其他依据")
        self.assertEqual(structure_fingerprint(resumed), structure_fingerprint(more))
        final = emit("final", "结果")
        self.assertIn("答复完成", badge(final))
        self.assertNotIn("stream_state", str(final))

    def test_short_success_only_uses_compact_header_for_simple_replies(self):
        def compact(phase):
            header = render(phase)["body"]["elements"][0]
            return "background_style" not in header

        p = self.phase()
        p.metrics = {"iteration": 1}
        p.body = "合计是 108。"
        self.assertFalse(compact(p))
        p.terminal = "final"
        self.assertTrue(compact(p))
        for attr, value in (("terminal", "error"), ("body", "甲" * 61), ("body", "甲\n乙"),
                            ("metrics", {"iteration": 2}), ("metrics", {"iteration": 1, "elapsed": 9}), ("tool_count", 1)):
            with self.subTest(attr=attr):
                prior = getattr(p, attr)
                setattr(p, attr, value)
                self.assertFalse(compact(p))
                setattr(p, attr, prior)

    def test_quick_themed_reply_keeps_title_static_art_and_usage(self):
        p = self.phase()
        p.header = {"style": "lunar", "title": "我的月相", "png": "still", "gif": "animated"}
        p.body, p.terminal = "收到。", "final"
        p.metrics = {"iteration": 1, "elapsed": 8}
        card = render(p)
        self.assertEqual(card["body"]["vertical_spacing"], "4px")
        self.assertIn("我的月相", json.dumps(card, ensure_ascii=False))
        self.assertIn("still", json.dumps(card))
        self.assertNotIn("animated", json.dumps(card))
        self.assertEqual(card["body"]["elements"][-1]["element_id"], "metrics")
        p.metrics["elapsed"] = 9
        self.assertEqual(render(p)["body"]["vertical_spacing"], "10px")

    def test_legacy_phase_recovery_preserves_previous_combined_motion(self):
        for typing in (True,False):
            p=self.phase();p.typing=typing
            legacy=json.loads(p.encode());legacy.pop('activity_motion')
            restored=Phase.decode(json.dumps(legacy))
            self.assertEqual(restored.activity_motion,typing)
            self.assertEqual(restored.typing,typing)

    def test_cold_eta_is_secondary_and_historical_failure_is_not_a_blocker_label(self):
        p=self.phase();p.metrics={'iteration':3,'eta':{'state':'cold','samples':2,'minimum':5}}
        p.tools={'a':{'label':'read_file','state':'failed','iteration':2,'outcome':'请求超时'}}
        rows=render(p)['body']['elements'][-1]['elements']
        self.assertEqual(sum(r.get('element_id') == 'usage_summary' for r in rows), 1)
        self.assertNotIn('积累中',json.dumps(rows,ensure_ascii=False))
        self.assertIn('调用失败',json.dumps(rows,ensure_ascii=False))
        self.assertIn('请求超时',json.dumps(rows,ensure_ascii=False))
        self.assertNotIn('已恢复',json.dumps(rows,ensure_ascii=False))

    def test_groups_keep_parallel_start_order_and_model_only_iteration(self):
        p=self.phase()
        p.tools={'z':{'label':'web_search','state':'done','iteration':1,'preview':'first'},
                 'a':{'label':'terminal','state':'failed','iteration':1,'preview':'second'},
                 'b':{'label':'web_extract','state':'running','iteration':2}}
        p.tool_count=3
        restored=Phase.decode(p.encode())
        rows=render(restored)['body']['elements'][-1]['elements']
        groups=[r for r in rows if r['tag']=='collapsible_panel' and r['element_id'].startswith('loop_')]
        self.assertEqual(len(groups),1)
        # The second round has no additional public facts, so its summary
        # remains visible without offering an empty expansion.
        self.assertTrue(any('web&#95;extract' in r.get('content','') for r in rows))
        first=json.dumps(groups[0],ensure_ascii=False)
        self.assertLess(first.index('first'),first.index('second'))
        self.assertIn('调用失败',first)
        self.assertIn('1 次失败',first)
        self.assertTrue(any('03' in r.get('content','') for r in rows))
        self.assertIn('Think 未记录',first)
        self.assertTrue(groups[0]['expanded'])
        self.assertNotIn('\n',groups[0]['header']['title']['content'])
        p.terminal='error'
        self.assertIn('状态未回传',json.dumps(render(p),ensure_ascii=False))

    def test_native_stage_intervals_parallel_tools_and_late_completion(self):
        now=[0.0];meter=TurnTelemetry(clock=lambda:now[0])
        meter.step(1)
        now[0]=2.3;meter.tool('a');meter.tool('b')
        now[0]=4;meter.tool('a',done=True);meter.tool('a',done=True)
        now[0]=5;meter.step(2);meter.step(2)
        now[0]=6;meter.tool('b',done=True)
        timeline=meter.snapshot()['timeline']
        self.assertEqual(timeline[0]['model_elapsed'],2.3)
        self.assertEqual(timeline[0]['tools_started'],2)
        self.assertEqual(timeline[0]['tools_done'],2)
        self.assertEqual(timeline[1]['model_elapsed'],1)
        now[0]=8;frozen=meter.finish()
        now[0]=99;meter.step(3);meter.tool('c')
        self.assertEqual(meter.snapshot(),frozen)
        self.assertEqual(frozen['timeline'][1]['model_elapsed'],3)
        self.assertFalse(frozen['timeline'][1]['model_active'])

    def test_thousand_rounds_have_bounded_payload_and_no_fabricated_history(self):
        from moonawn_feishu.model import Event
        now=[0.0];meter=TurnTelemetry(clock=lambda:now[0]);p=self.phase()
        for i in range(1,1001):
            meter.step(i);now[0]+=.5;meter.tool(str(i));now[0]+=.2;meter.tool(str(i),done=True)
            p.apply(Event(p.identity,str(i),i,'tool','terminal',str(i),'done',
                          {'iteration':i,'elapsed':.2,'preview':'核对数据'}))
        p.metrics=meter.finish();p.terminal='final'
        panel=render(p)['body']['elements'][-1]
        groups=[r for r in panel['elements'] if r['tag']=='collapsible_panel' and r['element_id'].startswith('loop_')]
        self.assertEqual(len(groups),5)
        self.assertEqual(len(meter.steps),5)
        self.assertEqual(len(p.tools),12)
        # Compact facts remain bounded independently of history length.
        self.assertLess(len(json.dumps(panel,ensure_ascii=False).encode()),7000)
        self.assertIn('共 1000 轮',json.dumps(panel,ensure_ascii=False))
        self.assertNotIn('loop_995',json.dumps(panel))
        self.assertEqual([x['element_id'] for x in groups if x['expanded']], ['loop_1000'])
        p.tools['998']['state'] = 'failed'
        p.tools['997']['state'] = 'running'
        panels = render(p)['body']['elements'][-1]['elements']
        self.assertEqual([x['element_id'] for x in panels if x.get('expanded')],
                         ['loop_997', 'loop_998', 'loop_1000'])
        self.assertTrue(all('\n' not in x['header']['title']['content'] for x in groups))

    def test_unknown_completion_does_not_fabricate_model_boundary(self):
        now=[0.0];meter=TurnTelemetry(clock=lambda:now[0]);meter.step(1)
        now[0]=1;meter.tool('missing-start',done=True)
        self.assertTrue(meter.snapshot()['timeline'][0]['model_active'])
        self.assertEqual(meter.snapshot()['timeline'][0]['tools_started'],0)

class AssetTests(unittest.IsolatedAsyncioTestCase):
    async def test_asset_cache_is_bound_to_app_profile_and_bytes(self):
        class Wire:
            calls=0
            async def upload_image(self,data):
                self.calls+=1
                assert data.startswith(b'GIF89a')
                return 'img_fixture'
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d)/'test.db');wire=Wire()
            self.assertEqual(await prepare_ripple(store,wire,('a','a','p')),'img_fixture')
            await prepare_ripple(store,wire,('a','a','p'))
            self.assertEqual(wire.calls,1)
            await prepare_ripple(store,wire,('b','b','p'))
            await prepare_ripple(store,wire,('b','b','q'))
            self.assertEqual(wire.calls,3)
            store.close()

    async def test_masthead_and_live_icon_have_separate_receipts(self):
        class Wire:
            def __init__(self):
                self.uploads = []
            async def upload_image(self, data):
                self.uploads.append(data)
                return f"img_{len(self.uploads)}"

        with tempfile.TemporaryDirectory() as folder:
            store, wire = Store(Path(folder) / "test.db"), Wire()
            try:
                binding = ("tenant", "bot", "profile")
                orbit, graphic, galaxy = await asyncio.gather(prepare_ripple(store, wire, binding),
                                                             prepare_masthead(store, wire, binding),
                                                             prepare_galaxy(store, wire, binding))
                self.assertEqual(len({orbit, graphic, galaxy}), 3)
                self.assertTrue(any(data.startswith(b"\x89PNG") for data in wire.uploads))
                self.assertEqual(await prepare_masthead(store, wire, binding), graphic)
                self.assertEqual(await prepare_galaxy(store, wire, binding), galaxy)
                self.assertEqual(len(wire.uploads), 3)
            finally:
                store.close()

    async def test_upload_failure_preserves_static_delivery_and_cancellation(self):
        class Wire:
            async def upload_image(self,data):raise ValueError('failed')
        class Cancel:
            async def upload_image(self,data):raise asyncio.CancelledError()
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d)/'test.db')
            self.assertEqual(await prepare_ripple(store,Wire(),('a','a','p')),'')
            with self.assertRaises(asyncio.CancelledError):await prepare_ripple(store,Cancel(),('a','a','p'))
            store.close()
