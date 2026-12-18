"""Hermes display previews, kept separate from raw tool arguments/results."""
from __future__ import annotations

import math
import re
from urllib.parse import urlsplit


_LOCAL_PATH = re.compile(
    r"(?:file://)?/(?:Users|home|opt|tmp|var|mnt|etc|workspace|work|private|root|acceptance-home)"
    r"(?:/[^\s，。；`\x22\x27<>]*|(?=$|[\s，。；、：,;:!?）)\]\x22\x27`<>]))"
    r"|(?:[A-Za-z]:[\\/]|~/)[^\s，。；`\x22\x27<>]*"
)


def redact_paths(value):
    return _LOCAL_PATH.sub("[内部路径]", value)


def safe_detail(value, limit=240):
    text = str(value or "")
    try:
        from agent.redact import redact_sensitive_text
        text = redact_sensitive_text(text, force=True)
    except Exception:
        pass
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)
    text = re.sub(r"(?i)(?:bearer\s+\S+|sk[-_][A-Za-z0-9_-]{8,}|(?:api[_-]?key|token|secret|password|authorization)\s*[\"']?\s*[:=]\s*(?:\"[^\"]*\"|'[^']*'|\S+))", "[已隐藏]", text)
    def url(match):
        try:
            parsed = urlsplit(match.group())
            return (parsed.hostname or "链接") + ("/…" if parsed.path or parsed.query else "")
        except ValueError:
            return "[链接已隐藏]"
    text = re.sub(r"https?://[^\s<>]+", url, text)
    text = redact_paths(text)
    text = re.sub(r"\b(?:ou_|oc_|om_|cli_)[A-Za-z0-9]+\b", "[内部标识]", text)
    # Preserve operators and punctuation from the native preview. Markdown
    # escaping belongs to render.literal; deleting '*' silently changes 37*37
    # into 3737 and repeated sanitization used to damage redaction markers too.
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _delegate_preview(args):
    """Public child-profile/role label only; never expose delegated prompt text."""
    if not isinstance(args, dict):
        return "↳ Delegate"
    parts = []
    target = safe_detail(args.get("profile") or args.get("target_profile") or args.get("route") or "", 32)
    role = safe_detail(args.get("role") or args.get("agent_type") or args.get("type_name") or "", 32)
    if target:
        parts.append(target)
    if role and role != target:
        parts.append(role)
    return "↳ Delegate " + " · ".join(parts) if parts else "↳ Delegate"


def native_preview(tool_name, args):
    # These fields can be source code, stored memory or typed credentials.
    # Native names/status remain visible without copying their payloads.
    if tool_name in {"memory", "session_search", "session_recall", "execute_code", "browser_exec", "browser_type"}:
        return ""
    if tool_name == "delegate_task":
        return _delegate_preview(args)
    try:
        from agent.display import prepare_tool_preview
        display_args = args
        omitted = False
        if tool_name == "terminal" and isinstance(args, dict):
            command = str(args.get("command", ""))
            if "\n" in command or "<<" in command:
                # Native shell summarization may flatten heredoc source or
                # draft text into its preview. Only pass its invocation line
                # to the display helper; execution still receives all args.
                first = command.lstrip().splitlines()[0] if command.strip() else ""
                display_args = dict(args, command=first.split("<<", 1)[0].rstrip())
                omitted = True
        preview = prepare_tool_preview(tool_name, display_args, fallback="", max_len=0)
        if omitted:
            # The first line of python -c "... can end inside a quote. A
            # complete, truthful invocation category is more useful than a
            # fragment. Never inspect code to guess its intent or disclose it.
            first = command.lstrip().splitlines()[0]
            executable = re.match(r"(?:[^\s]*/)?(python(?:\d+(?:\.\d+)*)?|node|ruby|perl|bash|sh|zsh)(?=\s|$)", first)
            names = {'python': 'Python 脚本', 'node': 'JavaScript 脚本', 'ruby': 'Ruby 脚本',
                     'perl': 'Perl 脚本', 'bash': 'Shell 脚本', 'sh': 'Shell 脚本', 'zsh': 'Shell 脚本'}
            name = re.sub(r'\d[\d.]*$', '', executable.group(1)) if executable else ''
            return names.get(name, '多行命令') + ' · 多行内容已省略'
        return safe_detail(preview.text, 180)
    except Exception:
        # Older hosts may lack the display helper; never substitute raw JSON.
        return ""


def native_outcome(tool_name, result):
    try:
        from agent.display import _detect_tool_failure
        failed, suffix = _detect_tool_failure(tool_name, result)
        return bool(failed), safe_detail(suffix, 120)
    except Exception:
        failed = isinstance(result, dict) and bool(result.get("error") or result.get("is_error") or result.get("success") is False)
        return failed, ""


def native_action(tool_name):
    """Use Hermes' public action label; never infer purpose from private text."""
    if tool_name == "delegate_task":
        return "委派子体"
    try:
        from agent.display import get_tool_verb
        return safe_detail(get_tool_verb(tool_name), 72)
    except Exception:
        return ""


def clean_tool_data(data):
    clean = {}
    for key, limit in (("preview", 240), ("outcome", 120), ("action", 72)):
        value = safe_detail(data.get(key), limit)
        if value:
            clean[key] = value
    for key in ("elapsed", "iteration"):
        value = data.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0:
            clean[key] = round(value, 1) if key == "elapsed" else int(value)
    return clean
