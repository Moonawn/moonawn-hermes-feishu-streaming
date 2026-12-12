"""Original header galaxy and inline orbit, cached per app and profile.

Uploaded once per app/profile and asset digest. A cosmetic failure never blocks
message delivery. This contains no remote key or credential.
"""
import asyncio
import base64
import hashlib
import json
import logging
from importlib.resources import files
import zlib

_RIPPLE = (
    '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'
)


def ripple_bytes():
    return zlib.decompress(base64.b64decode(_RIPPLE))


def masthead_bytes():
    return files(__package__).joinpath("art", "galaxy.png").read_bytes()


def galaxy_bytes():
    return files(__package__).joinpath("art", "galaxy.gif").read_bytes()


async def prepare_ripple(store, wire, binding):
    return await _prepare_asset(store, wire, binding, "ripple", ripple_bytes)


async def prepare_masthead(store, wire, binding):
    return await _prepare_asset(store, wire, binding, "masthead", masthead_bytes)


async def prepare_galaxy(store, wire, binding):
    return await _prepare_asset(store, wire, binding, "galaxy", galaxy_bytes)


STARFLOW_STAGES = {"tool": "gif", "write": "gif", "pause": "png", "error": "png"}


async def prepare_theme(store, wire, binding, slug):
    """Only invoked on explicit style selection. Optional images can fail independently."""
    from .headers import SCENES, THEMES
    if slug == "river":
        # Preserve the shipped river assets and their existing upload cache.
        names = {"png": "starflow.png", "gif": "starflow.gif"}
        names.update({stage: f"starflow-{stage}.{ext}" for stage, ext in STARFLOW_STAGES.items()})
    elif slug in SCENES:
        names = {"png": f"{slug}-still.png", "gif": f"{slug}-wait.gif",
                 "tool": f"{slug}-tool.gif", "write": f"{slug}-write.gif"}
    elif slug in THEMES and slug != "starflow":
        names = {"png": f"{slug}.png", "gif": f"{slug}.gif"}
    else:
        raise ValueError("unknown theme")

    async def asset(name):
        return await _prepare_asset(store, wire, binding, name, files(__package__).joinpath("art", name).read_bytes)

    keys = await asyncio.gather(*(asset(name) for name in names.values()))
    return {stage: key for stage, key in zip(names, keys) if key}


async def _prepare_asset(store, wire, binding, name, load):
    try:
        data = load()
        namespace = json.dumps(tuple(binding), ensure_ascii=True)
        key = f"asset:{name}:" + hashlib.sha256(namespace.encode() + data).hexdigest()
        old = store.operation(key)
        if old and old.get("image_key"):
            return old["image_key"]
        image_key = await asyncio.wait_for(wire.upload_image(data), timeout=6)
        if not isinstance(image_key, str) or not image_key.startswith("img_"):
            raise ValueError("invalid image receipt")
        store.save_operation(key, {"state": "done", "image_key": image_key})
        return image_key
    except Exception:
        logging.getLogger(__name__).warning("Card artwork unavailable: %s", name)
        return ""
