"""Explicit profile identity resolution for Multiplex multi-profile streaming.

Never exposes host paths, credentials or private prompts; produces only
sanitized public display labels and optional default header theme choices.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re

from .headers import SCENES, THEMES

_SAFE_PROFILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")
_SAFE_LABEL = re.compile(r"[^\w\u4e00-\u9fff·\- ]+", re.UNICODE)


def sanitize_identity_label(value: str | None, *, limit: int = 16) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = _SAFE_LABEL.sub("", value).strip()
    cleaned = " ".join(cleaned.split())
    if not cleaned or "://" in cleaned or cleaned.lower().startswith(("sk-", "sk_")):
        return ""
    return cleaned[:limit]


def resolve_profile_name(home_path: Path, explicit: str | None = None) -> str:
    if isinstance(explicit, str):
        cand = explicit.strip()
        if cand and _SAFE_PROFILE.fullmatch(cand):
            return cand
    resolved = Path(home_path).resolve()
    parts = resolved.parts
    if len(parts) >= 2 and parts[-2] == "profiles" and _SAFE_PROFILE.fullmatch(parts[-1]):
        return parts[-1]
    return "default"


def _valid_style(style: str | None) -> str:
    if not isinstance(style, str):
        return ""
    s = style.strip().lower()
    if s in SCENES or s in THEMES or s == "galaxy":
        return s
    return ""


def _load_identity_file(home_path: Path | None) -> dict:
    if home_path is None:
        return {}
    cfg_path = Path(home_path) / "moonawn-feishu" / "identity.json"
    try:
        if cfg_path.is_file() and not cfg_path.is_symlink() and cfg_path.stat().st_size <= 8192:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}
    return {}


def resolve_profile_identity(
    profile_name: str,
    *,
    home_path: Path | None = None,
    env: dict | None = None,
) -> dict:
    """Resolve safe public identity metadata for the active Hermes profile.

    Backward compatibility: ``default`` with no explicit override keeps an
    empty ``identity_label`` and ``default_style`` so legacy single-profile
    renders stay byte-for-byte identical. Non-default child profiles (such as
    ``work``) automatically receive a visible identity label and distinct
    light/dark-adaptive ``dust`` (浮念) default scene unless overridden.
    """
    source_env = os.environ if env is None else env
    file_cfg = _load_identity_file(home_path)
    env_key = f"MOONAWN_FEISHU_IDENTITY_{re.sub(r'[^A-Za-z0-9]+', '_', profile_name).upper()}"
    raw_label = (
        source_env.get(env_key)
        or source_env.get("MOONAWN_FEISHU_IDENTITY_LABEL")
        or file_cfg.get("label")
        or file_cfg.get("display_name")
        or ""
    )
    label = sanitize_identity_label(raw_label)
    raw_style = (
        source_env.get(f"MOONAWN_FEISHU_STYLE_{re.sub(r'[^A-Za-z0-9]+', '_', profile_name).upper()}")
        or source_env.get("MOONAWN_FEISHU_DEFAULT_STYLE")
        or file_cfg.get("default_style")
        or ""
    )
    default_style = _valid_style(raw_style)

    raw_locale = (
        source_env.get(f"MOONAWN_FEISHU_LOCALE_{re.sub(r'[^A-Za-z0-9]+', '_', profile_name).upper()}")
        or source_env.get("MOONAWN_FEISHU_LOCALE")
        or file_cfg.get("locale")
        or ""
    )
    locale = str(raw_locale).strip().lower()
    if locale not in {"en", "zh"}:
        locale = ""

    raw_transient = file_cfg.get("transient_banner")
    env_transient = source_env.get("MOONAWN_FEISHU_TRANSIENT_BANNER")
    if isinstance(env_transient, str) and env_transient.strip().lower() in {"1", "true", "yes", "on"}:
        transient_banner = True
    elif isinstance(env_transient, str) and env_transient.strip().lower() in {"0", "false", "no", "off"}:
        transient_banner = False
    else:
        transient_banner = bool(raw_transient)

    raw_header_mode = (
        source_env.get("MOONAWN_FEISHU_HEADER_MODE")
        or file_cfg.get("header_mode")
        or ""
    )
    header_mode = str(raw_header_mode).strip().lower()
    if header_mode not in {"studio", "classic"}:
        header_mode = ""

    if profile_name != "default":
        if not label:
            label = sanitize_identity_label(profile_name)
        if not default_style:
            default_style = "dust"

    result = {
        "profile_name": profile_name,
        "identity_label": label,
        "default_style": default_style,
    }
    if locale:
        result["locale"] = locale
    if transient_banner:
        result["transient_banner"] = True
    if header_mode:
        result["header_mode"] = header_mode
    return result
