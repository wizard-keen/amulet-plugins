# Structure Lister — an Amulet Editor operation for Bedrock worlds
# by Wizard Keen — https://github.com/wizard-keen/amulet-plugins (MIT licence)
#
# Lists every structure saved inside the world with /structure save ... disk
# (stored in the database as "structuretemplate_<name>"). For each one it shows
# the size, the blocks/entities it holds, and for dropped items: the item, the
# count, and any can_place_on / can_destroy rules.
#
# Read-only: it never changes the world. The selection is ignored.
# Install: save into Amulet's plugins/operations folder, restart Amulet,
# choose "Structure Lister" in the Operations tab and press Run Operation.

import os
import time

from amulet.api.selection import SelectionGroup
from amulet.api.level import BaseLevel
from amulet.api.data_types import Dimension

import amulet_nbt

OUTPUT_FOLDER = ""   # "" = plugins\structure_reports
PREFIX = b"structuretemplate_"


def _load_nbt(data):
    """Decode Bedrock little-endian NBT, coping with different amulet_nbt versions."""
    errors = []
    attempts = []
    for name in ("utf8_escape_decoder", "utf8_decoder"):
        dec = getattr(amulet_nbt, name, None)
        if dec is not None:
            attempts.append({"compressed": False, "little_endian": True, "string_decoder": dec})
    attempts.append({"compressed": False, "little_endian": True})
    for kwargs in attempts:
        try:
            return amulet_nbt.load(data, **kwargs)
        except Exception as e:
            errors.append(repr(e))
    raise ValueError("; ".join(errors))


def _py(tag):
    """Turn an NBT tag into plain Python (dict / list / str / number)."""
    for attr in ("compound", "tag"):
        inner = getattr(tag, attr, None)
        if inner is not None and not hasattr(tag, "items"):
            return _py(inner)
    if hasattr(tag, "items") and callable(tag.items):
        return {str(k): _py(v) for k, v in tag.items()}
    if isinstance(tag, (str, int, float, bool)) or tag is None:
        return tag
    for attr in ("py_data", "py_str", "py_int", "py_float", "value"):
        try:
            v = getattr(tag, attr)
        except Exception:
            continue
        if callable(v) or v is None:
            continue
        if isinstance(v, (list, tuple)):
            return [_py(x) for x in v]
        if hasattr(v, "items") and callable(v.items):
            return {str(k): _py(x) for k, x in v.items()}
        if isinstance(v, (bytes, bytearray)):
            return v.hex()
        return v
    try:
        return [_py(x) for x in tag]
    except Exception:
        return str(tag)


def _structure_keys(db):
    """Yield (key, value) for every structuretemplate_ entry, whatever the leveldb wrapper offers."""
    end = PREFIX[:-1] + bytes([PREFIX[-1] + 1])
    iterate = getattr(db, "iterate", None)
    if iterate is not None:
        try:
            for k, v in iterate(PREFIX, end):
                if k.startswith(PREFIX):
                    yield k, v
            return
        except TypeError:
            pass
        for k, v in iterate():
            if k.startswith(PREFIX):
                yield k, v
        return
    keys = getattr(db, "keys", None)
    if keys is not None:
        for k in keys():
            if k.startswith(PREFIX):
                yield k, db.get(k)
        return
    for k, v in db:  # plain iteration
        if k.startswith(PREFIX):
            yield k, v


def _describe(name, data):
    lines = [f"STRUCTURE: {name}"]
    try:
        s = _py(_load_nbt(data))
    except Exception as e:
        return lines + [f"  (could not decode: {e})", ""]
    size = s.get("size")
    lines.append(f"  Size: {size}")
    st = s.get("structure", {}) if isinstance(s, dict) else {}
    palette = (st.get("palette", {}) or {}).get("default", {}) or {}
    blocks = [b.get("name") for b in (palette.get("block_palette") or []) if isinstance(b, dict)]
    non_air = [b for b in blocks if b not in ("minecraft:air", "minecraft:structure_void")]
    lines.append(f"  Blocks: {', '.join(sorted(set(non_air))) if non_air else 'none'}")
    ents = st.get("entities") or []
    lines.append(f"  Entities: {len(ents)}")
    for e in ents:
        ident = e.get("identifier", "?")
        if "item" in str(ident):
            item = e.get("Item", {}) or {}
            iname = item.get("Name", "?")
            count = item.get("Count", "?")
            extra = []
            if item.get("CanPlaceOn"):
                extra.append(f"can_place_on={item.get('CanPlaceOn')}")
            if item.get("CanDestroy"):
                extra.append(f"can_destroy={item.get('CanDestroy')}")
            tag = item.get("tag")
            if tag:
                extra.append(f"tag keys={list(tag.keys()) if isinstance(tag, dict) else tag}")
            lines.append(f"    - dropped item: {iname} x{count}" + (f"  [{'; '.join(extra)}]" if extra else "  [no can_place_on!]"))
        else:
            lines.append(f"    - entity: {ident}")
    lines.append("")
    return lines


def list_structures(world: BaseLevel, dimension: Dimension, selection: SelectionGroup, options: dict):
    wrapper = world.level_wrapper
    db = getattr(wrapper, "level_db", None) or getattr(wrapper, "_level_db", None)
    if db is None:
        print("[Structure Lister] Couldn't open the world database. Bedrock worlds only.")
        return

    found = []
    for k, v in _structure_keys(db):
        found.append((k[len(PREFIX):].decode("utf-8", "replace"), v))
    found.sort()

    world_name = getattr(wrapper, "level_name", None) or "world"
    out = [
        "STRUCTURE REPORT",
        "=" * 60,
        f"World:      {world_name}",
        f"Generated:  {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"Found {len(found)} saved structure(s)",
        "",
    ]
    for name, data in found:
        out += _describe(name, data)

    safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in str(world_name)).strip()
    folder = OUTPUT_FOLDER or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "structure_reports")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"structures_{safe}_{time.strftime('%Y-%m-%d_%H-%M-%S')}.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    print(f"[Structure Lister] Found {len(found)} structure(s): {', '.join(n for n, _ in found) or 'none'}")
    print(f"[Structure Lister] Report saved to: {path}")


export = {
    "name": "Structure Lister",
    "operation": list_structures,
}
