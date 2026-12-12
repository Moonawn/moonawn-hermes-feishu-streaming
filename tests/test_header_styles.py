import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from moonawn_feishu.controls import ControlService, panel_card
from moonawn_feishu.engine import Engine
from moonawn_feishu.headers import STYLE_LABELS, THEMES
from moonawn_feishu.model import Event, Identity, Phase, Route
from moonawn_feishu.render import body_text, render
from moonawn_feishu.runtime import Runtime, Scope
from moonawn_feishu.store import Store


def images(card):
    return [e["img_key"] for col in card["body"]["elements"][0]["columns"]
            for e in col["elements"] if e["tag"] == "img"]


class HeaderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name) / "test.db")
        self.addCleanup(self.store.close)
        self.route = Route("app", "app", "profile", "chat")
        self.source = SimpleNamespace(chat_id="chat", user_id="person", thread_id="topic")
        self.wire = SimpleNamespace(upload_image=AsyncMock(side_effect=lambda data:
            "img_" + ("gif" if data.startswith(b"GIF") else "png")))
        self.transport = SimpleNamespace(wire=self.wire, binding=("app", "app", "profile"))
        self.controls = ControlService(SimpleNamespace(_moonawn_profile="profile"), self.store, self.transport)

    async def test_each_pair_and_state_uses_its_own_native_header(self):
        signatures = set()
        for slug in THEMES:
            await self.controls.set_header(self.source, slug, "<标题>")
            header = self.controls.header(self.source)
            self.assertEqual(header["style"], slug)
            phase = Phase(Identity(self.route, slug), header=header, body="正文")
            card = render(phase)
            self.assertEqual(images(card), ["img_gif"])
            self.assertEqual(body_text(card), "正文")
            self.assertIn("&lt;标题&gt;", json.dumps(card, ensure_ascii=False))
            signatures.add(json.dumps(card["body"]["elements"][0]["columns"], ensure_ascii=False))
            for attr, value in [("activity_motion", False), ("status", "waiting"), ("seal", "closed"),
                                ("terminal", "error"), ("terminal", "cancel"), ("terminal", "final"),
                                ("metrics", {"eta": {"state": "finished"}})]:
                self.assertEqual(images(render(replace(phase, **{attr: value}))), ["img_png"])
        self.assertEqual(len(signatures), len(THEMES))
        self.assertEqual(self.wire.upload_image.await_count, 2 * len(THEMES) + 4)

    async def test_starflow_cache_and_partial_assets_are_isolated(self):
        import hashlib
        def upload(data):
            if data == (Path(__file__).parents[1] / "src/moonawn_feishu/art/starflow-tool.gif").read_bytes():
                raise OSError("optional asset unavailable")
            return "img_" + hashlib.sha256(data).hexdigest()[:8]
        self.wire.upload_image.side_effect = upload
        await self.controls.set_header(self.source, "星流", "夜航")
        header = self.controls.header(self.source)
        self.assertNotIn("tool", header)
        self.assertEqual(header["style"], "starflow")
        self.assertEqual(header["title"], "夜航")
        self.assertEqual(len({header[key] for key in ("gif", "png", "write", "pause", "error")}), 5)
        phase = Phase(Identity(self.route, "turn"), header=header,
                      tools={"t": {"label": "terminal", "state": "running"}})
        self.assertEqual(images(render(phase)), [header["gif"]])
        self.wire.upload_image.side_effect = lambda data: "img_recovered"
        await self.controls.set_header(self.source, "心流")
        self.assertEqual(self.wire.upload_image.await_count, 7)
        self.assertEqual(self.controls.header(self.source)["tool"], "img_recovered")
        self.assertEqual(images(render(phase)), [header["gif"]])
        await self.controls.set_header(self.source, "starflow")
        self.assertEqual(self.wire.upload_image.await_count, 7)

    async def test_preferences_scoped_cache_failure_and_immutable_continuation(self):
        await self.controls.set_header(self.source, "atlas", "星图笔记")
        for field in ("thread_id", "user_id", "chat_id"):
            other = SimpleNamespace(**{**vars(self.source), field: "other"})
            self.assertEqual(self.controls.header(other), {})
        await self.controls.set_header(self.source, "atlas")
        self.assertEqual(self.wire.upload_image.await_count, 2)
        saved = self.controls.header(self.source)
        self.wire.upload_image.side_effect = OSError("offline")
        await self.controls.set_header(self.source, "lunar")
        self.assertEqual(self.controls.header(self.source), saved)
        runtime = Runtime(Engine(self.store, self.transport))
        scope = Scope(self.route, "session", "in", saved)
        reply = runtime.begin(scope)
        await self.controls.set_header(self.source, "galaxy")
        self.assertEqual(self.controls.header(self.source), {})
        reply.phase.apply(Event(reply.identity, "done", 1, "final", text="好"))
        new_pref = replace(scope, header={})
        self.assertEqual(runtime.begin(new_pref, continuation=True).phase.header, saved)
        self.assertEqual(runtime.begin(replace(new_pref, inbound_message_id="next")).phase.header, {})
        self.assertEqual(Phase.decode(reply.phase.encode()).header, saved)
        original = json.loads(reply.phase.encode())
        del original["header"]
        self.assertEqual(Phase.decode(json.dumps(original)).header, {})

    def test_native_controls_offer_every_style_in_one_fold(self):
        actions = {s: s for s in ("new", "topic", "refresh", "typing", "motion")}
        actions.update({"style:"+s: s for s in STYLE_LABELS})
        card = panel_card([], "", actions, header_style="atlas")
        fold = next(e for e in card["body"]["elements"] if e.get("element_id") == "display_settings")
        self.assertFalse(fold["expanded"])
        buttons = [c["elements"][0] for row in fold["elements"] if "columns" in row for c in row["columns"] if c["elements"][0]["text"]["content"] in STYLE_LABELS.values()]
        self.assertEqual([b["text"]["content"] for b in buttons], [t.label for t in THEMES.values()])
        self.assertEqual(sum(b["type"] == "primary" for b in buttons), 1)
