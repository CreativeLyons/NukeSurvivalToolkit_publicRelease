"""Optional accelerator for the sampled Analyze button. Import in the GUI only."""

import math

import nuke

API_VERSION = 1


def native_factory():
    """Match the exact host build. Never search a comp's working directory."""
    import os
    import platform
    import sys

    if sys.platform != "darwin" or platform.machine() != "arm64":
        return None
    directory = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin")
    name = "BDEGrainAnalyze3_" + nuke.NUKE_VERSION_STRING.replace(".", "_")
    if name in nuke.plugins(nuke.REGISTERED):
        return getattr(nuke.nodes, name)
    path = os.path.join(directory, name + ".dylib")
    if not os.path.isfile(path):
        return None
    nuke.load(path)
    return getattr(nuke.nodes, name)


def native_curves(payload, frames, bins):
    # The receipt is written once, after all frames and fits succeed. Validate
    # every numeric field before assembling any Nuke curve script.

    if payload.startswith("error "):
        raise ValueError(payload[6:])
    fields = payload.split("|")
    if len(fields) != 4 or [int(f) for f in fields[0].split()] != frames:
        raise RuntimeError("Incomplete native analysis. Previous curves retained.")
    curves = []
    for channel, values in zip(("red", "green", "blue"), fields[1:]):
        numbers = list(map(float, values.split()))
        if (
            not 2 <= len(numbers) <= 2 * bins
            or len(numbers) % 2
            or not all(map(math.isfinite, numbers))
        ):
            raise RuntimeError("Invalid native " + channel + " response.")
        points = list(zip(numbers[::2], numbers[1::2]))
        if any(y <= 0 for x, y in points) or any(
            x >= next_x for (x, _), (next_x, _) in zip(points, points[1:])
        ):
            raise RuntimeError("Invalid native curve coordinates.")
        keys = " ".join(f"x{x} {y}" for x, y in points)
        curves.append(channel + " {curve " + keys + "}")
    return "\n".join(curves)


def measure(node, frames, bins, target, task, mask):
    """Return RGB curve text, None on cancel, or NotImplemented for Python."""
    factory = native_factory()
    if factory is None:
        return NotImplemented
    task.setMessage(f"Native RGB analysis • {len(frames)} frames")
    if task.isCancelled():
        return None
    # Keep temporary node edits out of Undo. The artist's final curve edit
    # happens after this scope, with the original undo state restored.
    nuke.Undo.disable()
    try:
        reader = factory(inputs=[node.node("CleanProbe"), node.node("GrainProbe")])
        try:
            reader["frame_count"].setValue(len(frames))
            reader["target"].setValue(target)
            reader["bins"].setValue(bins)
            reader["mask_mode"].setValue(mask)
            reader["rising"].setValue(node["curve_shape"].value() == "Rising")
            if task.isCancelled():
                return None
            nuke.execute(reader, nuke.FrameRanges(frames), views=[nuke.thisView()])
            if task.isCancelled():
                return None
            if reader.treeHasError():
                raise RuntimeError("Native analysis input failed.")
            return native_curves(reader["result"].value(), frames, bins)
        finally:
            nuke.delete(reader)
    finally:
        nuke.Undo.enable()
