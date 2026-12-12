"""Build a self-contained preview from real, entirely offline engine replays."""
from __future__ import annotations

import asyncio
import argparse
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from moonawn_feishu.engine import Engine
from moonawn_feishu.fake_lark import FakeLark
from moonawn_feishu.model import Event, Identity, Route
from moonawn_feishu.store import Store
from moonawn_feishu.controls import panel_card
from moonawn_feishu.telemetry import TurnTelemetry, DurationHistory


async def scenario(name, title, subtitle):
    with tempfile.TemporaryDirectory() as folder:
        store = Store(Path(folder) / "preview.db")
        fake = FakeLark()
        engine = Engine(store, fake, ripple_key="img_preview_activity", masthead_key="img_preview_masthead", galaxy_key="img_preview_galaxy")
        identity = Identity(Route("demo", "demo", "demo", "demo",
                                  "demo-topic" if name == "narrow" else ""), name)
        frames = []
        seq = 0

        async def emit(kind, text="", caption="", *, record=True, **kwargs):
            nonlocal seq
            engine.accept(Event(identity, f"{name}:{identity.phase}:{seq}", seq, kind, text, **kwargs))
            seq += 1
            await engine.sync(identity.key)
            if record:
                capture(caption)

        def capture(caption):
            phases = sorted(engine.phases.values(), key=lambda p: p.identity.phase)
            frames.append({
                "caption": caption,
                # Show what the fake server actually committed, not desired state.
                "cards": [deepcopy(c["card"]) for c in fake.cards.values()],
                "texts": [m["text"] for m in fake.messages.values()],
                "phases": [{"phase": p.identity.phase, "delivery": p.delivery,
                            "seal": p.seal, "terminal": p.terminal, "diagnostic": p.diagnostic,
                            "status": p.status, "typing": p.typing, "activity_motion": p.activity_motion}
                           for p in phases],
                "calls": dict(fake.counts),
            })

        await emit("begin", data={"header": {"footer": "compact"}} if name == "compact-footer" else {},
                   caption="消息已接收，先给出安静、明确的状态。")
        if name == "short":
            await emit("metrics", data={"iteration": 1, "model": "deepseek-flash", "elapsed": 1},
                       caption="等待首字")
            await emit("snapshot", "合计 108", "正文到达")
            await emit("metrics", data={"iteration": 1, "elapsed": 3, "model": "deepseek-flash",
                                        "usage": {"input": 216, "output": 12, "cache_read": 128, "cache_write": 0},
                                        "output_rate": 4, "rate_basis": "turn_elapsed", "api_calls": 1,
                                        "tools_started": 0, "tools_done": 0}, record=False)
            await emit("final", "合计 108，平均数是 36。", "短答完成")
        elif name == "reading":
            await emit("snapshot", "可以先建立一个小而稳定的版本。", "正文出现后成为视觉中心。")
            await emit("snapshot", "可以先建立一个小而稳定的版本。\n\n**先保证完整，再优化速度。**", "累计正文增量呈现，不重复发送整条消息。")
            await emit("final", "可以先建立一个小而稳定的版本。\n\n**先保证完整，再优化速度。**\n\n- 主回复生成完毕后保持不变。\n- 新的补充单独呈现，方便回看。\n- 工具过程默认收起，需要时再展开。\n\n这样既能及时看到进展，也能留下清晰的最终答案。",
                       "最终正文已回读一致，卡片完成封口。")
        elif name == "tools":
            await emit("tool", "阅读参考文档", "过程提示收进可展开的区域。", tool_id="read", tool_state="running")
            await emit("snapshot", "我正在整理不同方案的共同点。", "正文与执行过程分层。")
            await emit("tool", "阅读参考文档", "完成状态替换进行状态，不堆叠同一操作。", tool_id="read", tool_state="done")
            await emit("tool", "对照接口边界", "第二项操作仍位于同一个折叠区域。", tool_id="compare", tool_state="done")
            await emit("final", "**先把回答交付做稳定。**\n\n保留原有消息入口，将正文、执行过程和最终确认分别处理。流式更新只提交最新的可见状态，结束时核对完整正文。",
                       "主回复已冻结，后续内容不会覆盖它。")
            identity = replace(identity, phase=1)
            seq = 0
            await emit("begin", caption="显式开启一个补充阶段。")
            await emit("final", "补充一个细节：若发送结果暂时未知，应先核对原消息，再决定下一步。这样可以避免重复答复。",
                       "补充独立成卡；上面的主回复保留完整。")
        elif name == "uncertain":
            await emit("snapshot", "先保留当前已经生成的内容。", "已有一张卡片，接下来模拟终稿更新回执丢失。")
            fake.fail_next("update", "lost_ack")
            await emit("final", "最终内容已经生成。\n\n**即使更新回执丢失，也先核对原消息。**\n\n本次模拟中，服务器已写入终稿，只是确认响应没有返回。",
                       "服务器已写入，但客户端尚未确认；不另发备用文本。")
            await engine.sync(identity.key)
            capture("原卡回读与终稿一致，确认后封口。整个过程仍只有一份答复。")
        elif name == "stopped":
            await emit("snapshot", "目前已整理出两点：\n\n- 先保留完整正文。\n- 将执行过程放在次要位置。", "模拟用户在过程中停止。")
            await emit("cancel", caption="停止后保留已生成的内容，明确标记未继续执行。")
            await emit("snapshot", "迟到内容，不应出现", "迟到的回调被忽略，原内容保持不变。")
        elif name == "document":
            await emit("snapshot", "下面用一个小例子说明结构。", "复杂内容也沿用同一阅读样式。")
            fence = chr(96) * 3
            body = ("**把内容层与投递层分开。**\n\n"
                    "| 内容 | 呈现方式 |\n| --- | --- |\n| 正文 | 默认展开 |\n| 执行过程 | 默认折叠 |\n| 补充 | 独立阶段 |\n\n"
                    + fence + 'python\nreply.final("完整答案")\n' + fence
                    + "\n\n中文、空格、表格与代码都保留原文。较宽的代码只在代码区域内横向滚动。")
            await emit("snapshot", body[:body.index("默认展开") + 2], "表格行仍在生成。")
            await emit("snapshot", body[:body.index("完整答案") + 2], "代码块仍在生成。")
            await emit("final", body, "Markdown 原文完整保留，页面不横向溢出。")
        elif name == "failure":
            await emit("tool", "检查资料访问权限", "过程中的失败保留明确状态。", tool_id="read", tool_state="failed")
            await emit("error", "本次没有完成资料整理。\n\n目前无法读取需要的文档。你可以补充可访问的资料，再继续处理。\n\n已经完成的工作会保留，未完成的部分不会显示为成功。", "失败只呈现一次，不再重复追加相同兜底消息。")
            capture("相同错误回调不会产生第二份答复。")
        elif name == "long":
            await emit("snapshot", "正在整理较长的答复。", "较长正文先呈现简短进展。")
            paragraph = "阅读时保留段落之间的关系，让每一个结论都有完整的说明。正文超过卡片预算时，按顺序分段保留全部内容。中文、换行、标点与末尾都保持完整，不用截断换取表面上的成功。"
            body = "\n\n".join(f"{n + 1}. {paragraph}" for n in range(120)) + "\n\n全文结束 · END"
            await emit("snapshot", body[:-15], "正文超过卡片预算，卡内继续显示最近片段与执行状态。")
            await emit("final", body, "旧预览说明转为分段呈现；下方保留完整正文与最终尾标。")
        elif name == "queued":
            await emit("final", "**任务 A 已完成。**\n\n这份答复保留任务 A 的完整结果。", "第一份任务先完成。")
            identity = replace(identity, turn="queued-second-task")
            seq = 0
            await emit("begin", caption="第二份独立入站使用自己的投递身份。")
            await emit("final", "**任务 B 已完成。**\n\n排队任务独立答复，保留自己的结果和原请求归属。", "两份任务各有一份完整答复，互不覆盖。")
        elif name in {"telemetry", "narrow", "compact-footer"}:
            now = [0.0]
            history = DurationHistory(store, "demo")
            for i, seconds in enumerate([40, 55, 65, 80, 95]):
                history.record(f"demo-{i}", "demo/deepseek-flash", True, seconds,
                               shape={"iteration": 2, "tools": 1, "family": "none"})
            agent = SimpleNamespace(provider="demo", model="deepseek-flash", session_prompt_tokens=10000,
                                    session_completion_tokens=1000, session_api_calls=10, _last_turn_usage=None,
                                    session_cache_read_tokens=9000, session_cache_write_tokens=0, session_reasoning_tokens=0,
                                    context_compressor=SimpleNamespace(context_length=128000), reasoning_config={"effort": "high"})
            meter = TurnTelemetry(history, "demo-run", clock=lambda: now[0])
            meter.attach(agent)
            meter.step(1)
            await emit("snapshot", "我正在核对资料中的关键结论。", "正文渐进出现；此时提供方尚未回报 token。")
            now[0] = 8
            await emit("metrics", data={**meter.snapshot(), "progress": "正在比较两份资料的统计口径。"}, caption="公开中间进展收进 Agentloop，不替换正文；推理原文不采集。")
            agent.session_prompt_tokens += 3260
            agent.session_cache_read_tokens += 3000
            agent.session_completion_tokens += 420
            agent.session_api_calls += 1
            agent._last_turn_usage = {"reported": True}
            meter.tool("read", name='read_file')
            now[0] = 21
            await emit("tool", "核对参考资料", tool_id="read", tool_state="running", data={"iteration": 1, "preview": "比较资料中的关键结论"})
            await emit("metrics", data=meter.snapshot(), caption="模拟历史样本给出剩余区间；不把轮次上限当作完成度。")
            await emit("snapshot", "我正在核对资料中的关键结论。\n\n已经找到一致的部分，接下来整理分歧与建议。", "打字机只负责呈现新增长的正文。")
            now[0] = 30
            meter.tool("read", done=True)
            await emit("tool", "核对参考资料", tool_id="read", tool_state="done", data={"iteration": 1, "elapsed": 22, "outcome": "已完成"})
            meter.step(2)
            now[0] = 36
            agent.session_prompt_tokens += 4400
            agent.session_cache_read_tokens += 4000
            agent._last_turn_usage = {"prompt_tokens": 4400}
            agent.session_completion_tokens += 680
            agent.session_api_calls += 1
            await emit("metrics", data=meter.finish(success=True), caption="本次运行统计冻结，历史会话累计不混入。")
            await emit("final", "**资料已经整理完成。**\n\n主要结论、依据与分歧已分别列出。可以继续在当前会话追问，也可以打开会话面板，另开一个独立话题。", "最终内容一次补齐，终稿不排队等待打字动画。")
        elif name in {"studio", "marathon"}:
            # Synthetic public events, through the same bounded native renderer.
            # No model connection, private reasoning transcript or live tool call.
            now = [0.0]
            agent = SimpleNamespace(provider="demo", model="deepseek-flash", session_prompt_tokens=0,
                                    session_completion_tokens=0, session_api_calls=0, _last_turn_usage=None,
                                    session_cache_read_tokens=0, session_cache_write_tokens=0, session_reasoning_tokens=0)
            meter = TurnTelemetry(clock=lambda: now[0])
            meter.attach(agent)
            rounds = 100 if name == "marathon" else 4
            if name == "studio":
                frames[0]["hold_ms"] = 3500
            lead = "**周六上午，版画体验的时间更合适。**"
            schedule = (lead + "\n\n版画从 **10:30 到 11:45**，结束后离 12 点还有 15 分钟。"
                        "手工装订从 11:30 到 12:30，会超出半小时。")
            for iteration in range(1, rounds + 1):
                meter.step(iteration)
                now[0] += 2.4
                agent.session_prompt_tokens += 1200
                agent.session_cache_read_tokens += 1100
                agent.session_completion_tokens += 96
                agent.session_api_calls += 1
                agent._last_turn_usage = {"reported": True}
                await emit("metrics", data=meter.snapshot(), record=False)
                if iteration == 1:
                    capture("等待首段回复")
                calls = [("web_search", "搜索", "周六工作坊 · 活动场次", "找到 2 个场次")]
                if iteration == 2:
                    calls = [("web_extract", "读取", "版画体验 · 活动页", "请求超时"),
                             ("read_file", "读取", "手工装订 · 当日时间表", "读取完成")]
                elif iteration == 3:
                    calls = [("web_extract", "读取", "版画体验 · 活动页", "读取完成")]
                elif iteration == rounds:
                    calls = []
                elif name == "marathon":
                    calls = [("read_file", "读取", f"样本 {iteration:03d} · 场次核对", "核对完成")]
                for offset, (label, action, preview, outcome) in enumerate(calls):
                    call_id = f"demo-{iteration}-{offset}"
                    meter.tool(call_id, name=label)
                    await emit("tool", label, tool_id=call_id, tool_state="running",
                               data={"iteration": iteration, "action": action, "preview": preview}, record=False)
                if calls and name == "studio":
                    await emit("metrics", data=meter.snapshot(), caption="工具执行中")
                    if iteration == 2:
                        frames[-1]["hold_ms"] = 4500
                now[0] += 3.6 if calls else 2.4
                for offset, (label, action, preview, outcome) in enumerate(calls):
                    call_id = f"demo-{iteration}-{offset}"
                    meter.tool(call_id, done=True)
                    await emit("tool", label, tool_id=call_id,
                               tool_state="failed" if outcome == "请求超时" else "done",
                               data={"iteration": iteration, "elapsed": 3.6, "outcome": outcome}, record=False)
                await emit("metrics", data=meter.snapshot(), record=False)
                if iteration == 1:
                    await emit("snapshot", lead, "首段已到，等待后续输出")
                    if name == "studio":
                        frames[-1]["hold_ms"] = 5000
                elif iteration == 2:
                    capture("一项读取超时，另一项完成。失败原因保留在对应轮次，结果不会被包装成成功。")
                elif iteration == 3:
                    await emit("snapshot", schedule, "两份时间表已核对")
                elif iteration in {50, 100}:
                    capture(f"已回放 {iteration} 轮；客户端只收到最近 5 轮及保留的重要摘要。")
            await emit("metrics", data=meter.finish(success=True), record=False)
            await emit("final", schedule, "答复完成，统计已冻结")
        store.close()
        return {"id": name, "title": title, "subtitle": subtitle, "frames": frames}


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verification', type=Path, default=ROOT / 'artifacts/regressions/report.json')
    parser.add_argument("--review-output", type=Path, help="Also write a focused local card review")
    args = parser.parse_args()
    cases = [
        ("reading", "日常答复", "让正文成为中心"),
        ("tools", "工具与补充", "过程收起，主回复保留"),
        ("uncertain", "回执丢失", "先核对，避免双发"),
        ("stopped", "主动停止", "保留已经生成的内容"),
        ("document", "表格与代码", "保持原文与阅读节奏"),
        ("failure", "执行未完成", "失败清楚呈现一次"),
        ("long", "长文分段", "完整保留直到末尾"),
        ("queued", "独立任务", "各自答复，互不覆盖"),
        ("telemetry", "运行统计", "底部常驻 · 模型、用量与速率"),
    ]
    scenarios = [await scenario(*case) for case in cases]
    rows = [{"id": "demo-one", "title": "资料整理"}, {"id": "demo-two", "title": "方案讨论"}]
    demo_frames = []
    for mode in range(7):
        items = rows + ([{"id": "demo-new", "title": "新会话"}] if mode == 2 else [])
        actions = {k: "demo:" + k for k in ("topic", "new", "refresh", "typing", "motion")}
        actions.update({f"switch:{i}": f"demo:switch:{i}" for i in range(len(items))})
        current = "demo-two" if mode == 1 else "demo-new" if mode == 2 else "demo-one"
        card = panel_card(items, current, actions, busy=mode == 3, typing=mode not in {4,6}, motion=mode not in {5,6})
        cards, phases = [card], []
        if mode == 3:
            from moonawn_feishu.render import render
            from moonawn_feishu.model import Phase
            for n, text in enumerate(["资料整理正在继续，原有上下文保持独立。", "新的话题正在准备另一项任务，两个话题可以同时运行。"]):
                identity = Identity(Route("demo", "demo", "demo", "demo", f"topic-{n}", f"anchor-{n}"), f"run-{n}")
                p = Phase(identity, body=f"**话题 {'A · 资料整理' if n == 0 else 'B · 预算核对'}**\n\n" + text, status="working")
                p.metrics = {"elapsed": 36 if n == 0 else 8, "iteration": 3 if n == 0 else 1,
                             "model": "deepseek-flash", "usage": {"input": 3000 if n == 0 else 1200, "output": 180 if n == 0 else 40},
                             "output_rate": 5.0, "rate_basis": "turn_elapsed", "eta": {"state": "cold", "samples": 0}}
                cards.append(render(p, ripple_key="img_preview_activity", masthead_key="img_preview_masthead", galaxy_key="img_preview_galaxy"))
        demo_frames.append({"caption": ["点击继续可切换历史会话。", "当前会话已切换为方案讨论（模拟）。", "已新建一个空会话（模拟）。", "两个话题各自执行，运行中的会话禁止原地切换。", "打字机已关闭，下次回答立即呈现新文本（模拟）。", "状态动效已关闭，打字机设置独立保留（模拟）。", "正文即时呈现，状态动效静态（模拟）。"][mode],
                            "cards": cards, "texts": [], "phases": phases, "calls": {}})
    scenarios.append({"id": "sessions", "title": "会话工作台", "subtitle": "切换历史 · 独立话题并行", "frames": demo_frames})
    scenarios.extend([await scenario("studio", "完整任务体验", "检索 → 阅读 → 重试 → 整理"),
                      await scenario("marathon", "100 轮长任务", "近期轮次与异常摘要有界展示")])
    scenarios.append(await scenario("narrow", "窄话题统计", "精确指标 · 短标签"))
    scenarios.append(await scenario("short", "一句短答", "无工具调用"))
    scenarios.append(await scenario("compact-footer", "精简状态栏", "展开查看模型、缓存和均速"))
    verification_path = args.verification
    if verification_path.exists():
        verification = json.loads(verification_path.read_text())
        tests = verification["summary"]["tests_passed"] if verification["offline_passed"] else "待通过"
    else:
        tests = "未提供"
    data = {"scenarios": scenarios, "tests": tests}
    encoded = json.dumps(data, ensure_ascii=False, indent=2)
    (ROOT / "artifacts").mkdir(exist_ok=True)
    (ROOT / "artifacts/preview-data.json").write_text(encoded + "\n")
    template = (ROOT / "preview/template.html").read_text()
    from base64 import b64encode
    from moonawn_feishu.activity_asset import galaxy_bytes, masthead_bytes, ripple_bytes
    html = template.replace("__PREVIEW_DATA__", encoded.replace("<", "\\u003c"))
    html = html.replace("__RIPPLE_DATA__", "data:image/gif;base64," + b64encode(ripple_bytes()).decode())
    html = html.replace("__MASTHEAD_DATA__", "data:image/png;base64," + b64encode(masthead_bytes()).decode())
    html = html.replace("__GALAXY_DATA__", "data:image/gif;base64," + b64encode(galaxy_bytes()).decode())
    (ROOT / "artifacts/preview.html").write_text(html)
    if args.review_output:
        args.review_output.parent.mkdir(parents=True, exist_ok=True)
        args.review_output.write_text(html.replace('<body class="modern">', '<body class="modern showcase">', 1))
    print(f"Built {len(scenarios)} scenarios / {sum(len(s['frames']) for s in scenarios)} frames")


if __name__ == "__main__":
    asyncio.run(main())
