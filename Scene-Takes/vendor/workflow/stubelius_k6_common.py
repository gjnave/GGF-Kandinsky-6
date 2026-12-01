# Stubelius Ultimate Kandinsky 6 · What the nodes share
"""Shared helpers of the Stubelius K6 nodes.

Every piece of model work is done by another pack's node, called here by its class name at runtime (as ComfyUI
would run it): Kandinsky Lab's kandinsky6 and kandinsky6-sr nodes, ComfyUI's own loaders, and the optional
upscalers. Those packs stay separate installs; none of their code is carried in this pack.
"""
import logging

log = logging.getLogger(__name__)

EVENT = "stubelius_ultimate_k6"     # PromptServer events: stubelius_ultimate_k6.<name>
SEED_STRIDE = 1_000_003             # seed i of a run = the Director's seed + i of these
SEED_MASK = 0xffffffffffffffff
FPS = 24.0                          # Kandinsky 6 renders 5 s at 24 fps
FRAMES = 121                        # 4n+1 frames: 5.04 s


def cls_of(name):
    """The node class registered under `name` (any pack), or None."""
    from nodes import NODE_CLASS_MAPPINGS
    return NODE_CLASS_MAPPINGS.get(name)


def has(name):
    return cls_of(name) is not None


def execute_node(node_class, **kwargs):
    """Run a node's entry point: a comfy_api io.ComfyNode (classmethod `execute`) or a legacy node (FUNCTION)."""
    if hasattr(node_class, "execute"):
        return node_class.execute(**kwargs)
    fn_name = getattr(node_class, "FUNCTION", None)
    instance = node_class()
    if fn_name and hasattr(instance, fn_name):
        return getattr(instance, fn_name)(**kwargs)
    raise RuntimeError(f"[Stubelius K6] can't tell how to run the node {node_class!r}")


def unpack(out):
    """A node's return value (io.NodeOutput, tuple, list or {"result": ...}) as a tuple of outputs."""
    if out is None:
        return ()
    for attr in ("result", "args", "values", "outputs"):
        if hasattr(out, attr):
            val = getattr(out, attr)
            if callable(val):
                try:
                    val = val()
                except Exception:
                    continue
            if isinstance(val, (tuple, list)):
                return tuple(val)
    if isinstance(out, (tuple, list)):
        return tuple(out)
    if isinstance(out, dict) and isinstance(out.get("result"), (tuple, list)):
        return tuple(out["result"])
    return (out,)


def run(name, **kwargs):
    """Run the node `name` with these inputs; a clear error when its pack isn't installed."""
    node_class = cls_of(name)
    if node_class is None:
        raise RuntimeError(f"[Stubelius K6] the node '{name}' is not installed")
    return unpack(execute_node(node_class, **kwargs))


def norm(path):
    """A model name compared with forward slashes, in lower case (Windows lists them with backslashes)."""
    return str(path).replace("\\", "/").lower()


def first_match(options, *needles):
    """The first option holding one of the needles (tried in order), else the first option."""
    for needle in needles:
        n = norm(needle)
        for o in options:
            if n in norm(o):
                return o
    return options[0] if options else ""


def options_of(node, field, fallback):
    """The choices another pack's node offers for one of its inputs (its own model lists), or `fallback` when the
    pack isn't installed or the input isn't there."""
    node_class = cls_of(node)
    if node_class is None:
        return list(fallback)
    try:
        spec = node_class.INPUT_TYPES()
        entry = (spec.get("required") or {}).get(field) or (spec.get("optional") or {}).get(field)
        values = entry[0] if entry else None
        if isinstance(values, (list, tuple)):
            return list(values)
        if isinstance(entry, (list, tuple)) and len(entry) > 1 and isinstance(entry[1], dict):
            values = entry[1].get("options")
            if isinstance(values, (list, tuple)):
                return list(values)
    except Exception as e:
        log.debug("[Stubelius K6] %s.%s options: %s", node, field, e)
    return list(fallback)


def send(name, data):
    """Tell the windows something (PromptServer event stubelius_ultimate_k6.<name>); never fails a render."""
    try:
        from server import PromptServer
        sender = getattr(PromptServer.instance, "send_sync", None)
        if sender is not None:
            sender(f"{EVENT}.{name}", data)
    except Exception:
        pass
