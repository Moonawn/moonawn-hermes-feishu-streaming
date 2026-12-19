<div align="center">

# Starflow · Hermes Feishu Streaming Plugin

### Follow the progress. Keep the answer clear.

[简体中文](README.md) · **English**

[Preview](#preview) · [Quick start](#quick-start) · [Installation](docs/installation.md) · [User guide](docs/session-experience.md)

[![CI](https://github.com/Moonawn/starflow-hermes-feishu-streaming/actions/workflows/ci.yml/badge.svg)](https://github.com/Moonawn/starflow-hermes-feishu-streaming/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

</div>

**Stream Hermes answers in Feishu, follow task progress, and work across separate conversations.**

Keep the answer readable and expand execution details when needed. Model, tokens, elapsed time and average output rate share a compact footer. Resume a previous session or open another thread for a separate task.

**Published prerelease: `0.3.0rc9`. Compatibility target: Hermes 0.22.1.** The source is now a `0.3.0rc10.dev32` development preview with support for Hermes 0.23.5 and 1.0.2. See the [interaction design notes](docs/interaction-design.md) for Agentloop, sessions and configuration boundaries.

![Hermes Feishu: streamed answers and independent conversations](assets/cover.png)

## Starflow theme

Use `/resume` on Hermes 1.0.2 or `/sessions` on older supported hosts. Append `style starflow` and an optional title in the target topic. Hermes 1.0.2 requires the separately supplied official Feishu 2.0.1 package importable as `starflow_official`, with Starflow as the only platform registrar. Selecting Starflow now loads 洄光 (veil). Use `style dust` for 浮念 on the native surface, `style veil` to return to 洄光 or `style river` for the moonlit river. A switch applies from the next reply in this topic and keeps the title if omitted. Existing selections survive upgrades. Waiting, tool calls and writing use separate loops. The model and short session tag appear inside Agentloop. It rests during confirmation and at the end of the turn. The footer shows reported values only. After text appears, its average output rate includes tool waits. Open Agentloop for the five most recent rounds, time to first content, output span and exact input/output counts. Expand a tool for its summary or usage for cache, reasoning and call details. The timer and cumulative answer can update separately. The client controls playback and printing. Append `style galaxy` to restore the default.

Download the [offline design study](preview/starflow.html) and open it locally. It uses synthetic data. Its reader, topic overview and game scenario are concept interactions. The plugin uses native topics and delivers oversized replies in separate parts.

## Start with a message

| What you do in Feishu | What the plugin provides |
| :--- | :--- |
| Send a task | A progressively updated answer with the final response kept in the same card |
| Check progress | A metrics footer and expandable Agentloop/tool details |
| Return to an earlier conversation | A `/sessions` panel backed by native Hermes context |
| Start another task | An independent parallel thread, or explicit `/queue` for sequential tasks |

## Preview

The answer and metrics have distinct places. Execution details stay collapsed until needed.

![Streamed answer and compact metrics footer](assets/streaming.png)

<details>
<summary><strong>Expand Agentloop for tool calls and usage details</strong></summary>

![Expanded Agentloop and usage](assets/agentloop.png)

Calls are grouped by round. Important failures are retained, repeated successful summaries are combined, and the visible history has a bounded number of nodes.

</details>

<details>
<summary><strong>Switch sessions and open parallel threads</strong></summary>

![Session panel and two independent threads](assets/sessions.png)

Sessions use native Hermes context and permissions. A running session cannot be switched in place from the panel; a separate thread can handle another task.

</details>

The light UI images above use synthetic data rendered by the local demo. Feishu controls the actual client fonts, themes and component appearance.

<details>
<summary><strong>Actual Chrome Web interaction: rounds and individual calls</strong></summary>

![Agentloop disclosure in the actual Feishu Web client](assets/feishu-web-demo.gif)

A dedicated bot executed a task using fictional event data. This GIF combines three genuine interaction screenshots to show disclosure levels, not generation speed. Metrics are unaltered. Test-environment latency and a lingering native progress notification are documented in [verification and limits](docs/acceptance.md). [Static image](assets/feishu-web.png).

</details>

## Quick start

Download the [prerelease ZIP and SHA-256](https://github.com/Moonawn/starflow-hermes-feishu-streaming/releases/tag/v0.3.0rc9), then follow [installation and rollback](docs/installation.md) for an isolated test instance.

Requires **Python 3.11+, Unix and Hermes 0.22.1, 0.23.5 or 1.0.2**. The Python plugin reuses the host's native Feishu SDK, authentication and permissions.

```sh
git clone https://github.com/Moonawn/starflow-hermes-feishu-streaming.git
cd starflow-hermes-feishu-streaming
python3 scripts/verify.py
python3 scripts/build_release.py
```

This verifies the source and builds `dist/moonawn-feishu-<source-version>.zip` with a SHA-256 manifest. It does not install the plugin or connect a bot.

Use an isolated test instance first; follow [installation and rollback](docs/installation.md). One profile per process, with an in-process Python plugin. Do not let multiple streaming plugins own Feishu reply delivery at once. Detailed guides are currently in Chinese.

## Keep the process beside the answer

The footer shows **Agentloop · elapsed time · model · tokens · average output rate**. Expanded details include API calls, input/output usage, cache usage and tool status. Metrics come from native callbacks and reported usage, not character-count estimates.

Remaining-time estimates learn from successful runs. At least five comparable samples matching current progress are required; cold starts show accumulation progress. Average output rate includes model and tool waiting time, so it is not pure decoding throughput.

[Interaction and metric definitions →](docs/session-experience.md)

<details>
<summary><strong>Development checks and local preview</strong></summary>

The development source contains 188 offline tests and a catalog of 48 incident and product acceptance scenarios. CI is configured for Python 3.11–3.13 and the pinned Hermes 0.22.1 host, including plugin loading/unloading, native stop admission and SDK integration.

```sh
python3 scripts/verify.py
python3 scripts/build_preview.py
# Open artifacts/preview.html in a browser
```

Run `python3 scripts/verify_regressions.py` for per-incident results and explicit coverage gaps in `artifacts/regressions/`. See the [regression suite](docs/regression-suite.md) and [quality review](docs/quality-review.md).

HTML is only an offline interaction demo. Playwright checks its layout; neither is part of the Python runtime. Optional host and browser checks are described in the [installation guide](docs/installation.md).

</details>

## Current scope

Isolated live acceptance covered session switching, two parallel threads, stop isolation, explicit queues, metrics, attachment downloads and Chrome Web interaction. Mobile clients, sustained load, multiple profiles per process and complete live approval flows remain unverified.

[Verification and limits](docs/acceptance.md) · [Architecture](docs/architecture.md)

---

Inspired by the card design in the [official OpenClaw Feishu plugin](https://github.com/larksuite/openclaw-lark) and maintenance experience from the earlier [HLS fork](https://github.com/Moonawn/hermes-lark-streaming) ([upstream](https://github.com/Aowen-Nowor/hermes-lark-streaming)). [Credits](ACKNOWLEDGEMENTS.md) · [Third-party notices](docs/THIRD_PARTY_NOTICES.md)

[User guide](docs/session-experience.md) · [Issues](https://github.com/Moonawn/starflow-hermes-feishu-streaming/issues) · [MIT License](LICENSE) · [简体中文](README.md)

Copyright (c) 2026 Moonawn.
