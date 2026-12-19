<div align="center">

# Starflow 心流 · Hermes 飞书流式插件

### 看见进展，也看清答案。

**简体中文** · [English](README.en.md)

[效果预览](#效果预览) · [快速开始](#快速开始) · [安装接入](docs/installation.md) · [使用指南](docs/session-experience.md)

[![CI](https://github.com/Moonawn/starflow-hermes-feishu-streaming/actions/workflows/ci.yml/badge.svg)](https://github.com/Moonawn/starflow-hermes-feishu-streaming/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

</div>

**让 Hermes 在飞书里逐步回答、展示进展，并行处理不同任务。**

正文保持完整，执行过程按需展开。模型、Token、耗时和输出均速集中在底部；需要另一段上下文时，可以切换会话，也可以另开独立话题。

**已发布版本为 `0.3.0rc9`，兼容目标为 Hermes 0.22.1。** 当前源码为 `0.3.0rc10.dev32` 开发预览，适配 Hermes 0.23.5 和 1.0.2。Agentloop、多会话与配置边界见 [交互设计说明](docs/interaction-design.md)。

![Hermes 飞书流式交互：流式答复与独立会话](assets/cover.png)

## 心流主题

在当前话题选择样式，命令末尾可追加短标题。

| Hermes | 会话面板 | 选用心流 | 恢复默认 |
|---|---|---|---|
| 1.0.2 | `/resume` | `/resume style starflow 备货` | `/resume style galaxy` |
| 0.22.1、0.23.5 | `/sessions` | `/sessions style starflow 备货` | `/sessions style galaxy` |

选用心流时默认载入**洄光**，深色光带在卡头回旋。想让画面更轻，可以选**浮念**，细小光点随飞书的明暗底色聚散。等待、调用工具和书写各有一段循环，等你确认或任务结束时画面定格。

在 Hermes 1.0.2 中用 `/resume style 浮念` 或 `/resume style 洄光` 切换，也能在会话面板的「显示设置」中直接选择。原来的船景保留为 `/resume style 月下行舟`。只在当前话题的下一次答复生效，省略标题会沿用原有标题。升级后已选的风格保持原样。

底栏只显示已回报的数据，窄屏可换行。有正文后显示整轮输出均速，包含工具等待。展开 Agentloop 可查看模型、会话短号、最近五轮、首段等待、产出时长和输入输出量。点工具名看调用摘要，点用量看缓存读写、推理用量和调用统计。

心流用飞书原生组件分别更新计时和正文。较长的普通文本可以从首句接续打印，修订、长文换段和结束时整卡核对。动图使用 50 毫秒一帧的 GIF 素材，实际播放和出字节奏由飞书客户端控制。

[离线交互样卡](preview/starflow.html) 下载后用浏览器打开。样卡使用合成数据，分段阅读器、跨话题总览和对局示例仅用于设计验证。原生插件使用飞书话题和按段投递。

## 从一条消息开始

| 你在飞书里做的事 | 插件呈现的体验 |
| :--- | :--- |
| 发送一个任务 | 正文逐步出现，最终答案保留在同一张卡片 |
| 想了解运行进展 | 底部查看模型、Token、耗时和均速，展开 Agentloop 查看工具过程 |
| 想接着之前的话题聊 | 从会话面板选择历史会话，恢复对应上下文 |
| 还有另一项任务 | 另开独立话题并行处理；同一话题可用 `/queue` 依次执行 |

## 效果预览

正文与底部信息分层，过程默认收起，需要时再展开。

![流式答复与底部运行信息](assets/streaming.png)

<details>
<summary><strong>展开 Agentloop，查看调用过程与用量明细</strong></summary>

![Agentloop 展开后的分层明细](assets/agentloop.png)

按轮呈现模型阶段与工具调用，保留关键异常，合并重复的成功摘要。限制历史节点数量，避免长任务展开后堆满页面。

</details>

<details>
<summary><strong>切换会话，另开话题并行处理</strong></summary>

![会话列表与两个独立话题](assets/sessions.png)

会话使用 Hermes 原生上下文与权限。执行中的会话不能从面板原地切换，另开话题可继续处理其他任务。

</details>

以上浅色界面图来自同一渲染器的离线演示，使用合成数据；实际字体、主题与组件外观由飞书客户端决定。

<details>
<summary><strong>Chrome Web 实际效果：展开轮次，再查看单次调用</strong></summary>

![真实飞书 Web 的 Agentloop 折叠操作](assets/feishu-web-demo.gif)

专用测试机器人实际执行虚构活动数据的核对任务。动图由三张真实操作截图组成，仅展示折叠层级，不是生成速度演示；统计与耗时保持原值。测试环境出现的延迟和原生提示残留见 [验收记录](docs/acceptance.md)。[查看静态图](assets/feishu-web.png)。

</details>

## 快速开始

可直接下载 [预发布安装包与 SHA-256](https://github.com/Moonawn/starflow-hermes-feishu-streaming/releases/tag/v0.3.0rc9)，按 [安装与回退说明](docs/installation.md) 接入专用测试实例。

从源码构建需要 **Python 3.11+、Unix、Hermes 0.22.1、0.23.5 或 1.0.2**。运行时为 Python，复用宿主的原生 Feishu SDK、认证与权限。

```sh
git clone https://github.com/Moonawn/starflow-hermes-feishu-streaming.git
cd starflow-hermes-feishu-streaming
python3 scripts/verify.py
python3 scripts/build_release.py
```

产物为 `dist/moonawn-feishu-<源码版本>.zip`，附 SHA-256 清单。上面两步验证源码并构建插件包，不会自动接入机器人。

首次使用请按 [安装与回退说明](docs/installation.md) 接入独立测试实例。每进程一个 profile，使用进程内 Python plugin；避免多个流式插件同时接管 Feishu 答复。

## 把过程留在答案旁边

底部常驻 **Agentloop · 已耗时 · 模型 · Token · 输出均速**。详情中查看 API 次数、输入与输出用量、缓存及工具状态。统计来自原生回调和已回报的 usage，不按字数推算。

预计剩余时间随成功任务逐步积累：至少有 5 个满足当前进度的可比样本才显示范围；样本不足时显示积累进度。输出均速包含思考与工具等待，不代表模型的纯解码速度。

[交互与统计口径 →](docs/session-experience.md)

<details>
<summary><strong>开发验证与本地预览</strong></summary>

当前开发源码包含 188 项离线测试，并将历史事故与产品缺口整理为 48 个回归场景。CI 配置覆盖 Python 3.11–3.13，以及固定 Hermes 0.22.1 宿主的插件加载、卸载、原生停止路径和 SDK smoke 检查。

```sh
python3 scripts/verify_regressions.py
python3 scripts/build_preview.py
# 用浏览器打开 artifacts/preview.html
```

HTML 仅用于离线交互预览，Playwright 脚本用于布局检查，均不参与 Python 插件运行。可选宿主与浏览器验证步骤见 [安装说明](docs/installation.md)。

回归报告输出到 `artifacts/regressions/`，明确区分离线通过、部分覆盖和待实网验证。测试集说明见 [事故回归与实网验收](docs/regression-suite.md)，优化差距见 [技术与体验评估](docs/quality-review.md)。

</details>

## 当前范围

已在隔离测试环境验证会话切换、双话题并行、停止隔离、显式排队、统计、附件下载及 Chrome Web 交互。移动端、长期压力、多 profile 共进程与真实审批完整链路尚未完成验收。

[验收与限制](docs/acceptance.md) · [实现架构](docs/architecture.md)

---

参考 [OpenClaw 飞书官方插件](https://github.com/larksuite/openclaw-lark) 的卡片设计，以及此前 [HLS fork](https://github.com/Moonawn/hermes-lark-streaming)（[原项目](https://github.com/Aowen-Nowor/hermes-lark-streaming)）的维护经验。[来源说明](ACKNOWLEDGEMENTS.md) · [第三方许可](docs/THIRD_PARTY_NOTICES.md)

[使用指南](docs/session-experience.md) · [问题反馈](https://github.com/Moonawn/starflow-hermes-feishu-streaming/issues) · [MIT License](LICENSE) · [English](README.en.md)

Copyright (c) 2026 Moonawn.
