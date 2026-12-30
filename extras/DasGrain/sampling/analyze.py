"""Embedded in the optional Analyze sampled button."""

import math
import sys

import nuke
from response import fit, positions


def frames_for(node, first, last):
    if last < first:
        raise ValueError("Plate and degrained plate have no frames in common.")
    count = int(node["number_of_frames"].value())
    if not 0 <= count <= 4096:
        raise ValueError("Use 0–4096 automatic frames.")
    frames = set()
    if count:
        # Keep v1.8's cumulative rounding, including halfway cases.
        distance = (last - first) / count
        frame = first + distance / 2
        for _ in range(count):
            frames.add(round(frame))
            frame += distance

    for item in node["additional_frames"].value().split(","):
        if not item.strip():
            continue
        span = nuke.FrameRange(item.strip())
        step = abs(span.increment())
        if not step:
            raise ValueError("Frame step cannot be zero.")
        # Clip before expanding, preserving the stride of descending ranges too.
        start, end = sorted((span.first(), span.last()))
        start, end = max(first, start), min(last, end)
        start += (span.first() - start) % step
        extra = range(start, end + 1, step)
        if len(extra) > 4096:
            raise ValueError("Choose at most 4096 frames. Try a larger step.")
        frames.update(extra)
        if len(frames) > 4096:
            raise ValueError("Choose at most 4096 frames. Try a larger step.")
    if not frames:
        raise ValueError("Select frames inside the common plate range.")
    return sorted(frames)


def robust_measure(node, frames, samples, task, quality):
    total = {"Quick": 12000, "Balanced": 32000, "Detailed": 128000}[quality]
    if len(frames) > 512:
        raise ValueError("Use up to 512 frames for sampled analysis.")
    budget = min(65536, max(256, total // len(frames)))
    width, height = node.input(1).width(), node.input(1).height()
    if width <= 0 or height <= 0:
        raise ValueError("Invalid image dimensions.")
    clean = node.node("CleanProbe")
    grain = node.node("GrainProbe")
    masked = node.node("ChannelMerge1")["A"].value() != "none"
    invert = node["invert_1"].value()
    if masked and node.input(3) is None:
        raise ValueError("Connect the analysis mask or set it to none.")
    # Explicitly registered by the user. A plain Group never imports a plug-in.
    reader_module = sys.modules.get("NST_DasGrainNative")
    if getattr(reader_module, "API_VERSION", None) == 1:
        result = reader_module.measure(
            node, frames, samples, total, task, (2 if invert else 1) if masked else 0
        )
        if result is not NotImplemented:
            return result
    # Nuke 15 can cache a previous render's channel request. A one-pixel
    # request also resets a previous Node.sample read failure on retry.
    reader = node.node("ProbeRequest")
    scratch = reader["intensitydata"]
    saved = scratch.toScript()
    requests = [probe["temp_expr0"] for probe in (clean, grain)]
    previous = [knob.toScript() for knob in requests]
    channels = ("red", "green", "blue")
    data = [[], [], []]
    try:
        for i, frame in enumerate(frames):
            if task.isCancelled():
                return None
            task.setMessage(f"Sampling frame {frame}  ({i + 1}/{len(frames)})")
            task.setProgress(int(i * 90 / len(frames)))
            # Nuke caches the first sample context until a knob changes.
            # Invalidate both leaf ops before explicitly sampling this frame.
            if i == 0 and nuke.NUKE_VERSION_MAJOR != 15:
                nuke.execute(reader, frame, frame)
            for knob in requests:
                knob.setValue(f"({frame})")
            if nuke.NUKE_VERSION_MAJOR == 15:
                nuke.execute(reader, frame, frame)
            pixels = [
                point
                for row in positions(width, height, budget, frame)
                for point in row
            ]
            if masked:
                weights = [clean.sample("alpha", x, y, frame=frame) for x, y in pixels]
                if invert:
                    weights = [1.0 - w for w in weights]
            else:
                weights = [1.0] * len(pixels)
            levels = [
                (
                    clean.sample("red", x, y, frame=frame),
                    clean.sample("green", x, y, frame=frame),
                    clean.sample("blue", x, y, frame=frame),
                )
                for x, y in pixels
            ]
            initial = sum(map(len, data))
            for j, ((x, y), level, weight) in enumerate(zip(pixels, levels, weights)):
                if j % 2048 == 0 and task.isCancelled():
                    return None
                if weight <= 0 or not math.isfinite(weight):
                    continue
                for k, channel in enumerate(channels):
                    residual = grain.sample(channel, x, y, frame=frame)
                    if residual and math.isfinite(residual) and math.isfinite(level[k]):
                        data[k].append((level[k], residual, min(weight, 1.0)))
            # Node.sample can return zeros and only flag a failed Read on
            # the input tree. A masked frame with no support is otherwise valid.
            if clean.treeHasError() or grain.treeHasError():
                raise RuntimeError(f"Analysis input failed on frame {frame}.")
            if sum(map(len, data)) == initial and not masked:
                raise ValueError(
                    f"No residual on frame {frame}. Check the plate and degrain or exclude this frame."
                )
    finally:
        scratch.clearAnimated()
        scratch.fromScript(saved)
        for knob, value in zip(requests, previous):
            knob.fromScript(value)
    curves = []
    for i, channel in enumerate(channels):
        if task.isCancelled():
            return None
        task.setMessage("Fitting " + channel)
        task.setProgress(90 + i * 3)
        try:
            points = fit(data[i], samples, node["curve_shape"].value() == "Rising")
        except ValueError as exc:
            raise ValueError(f"{channel}: {exc}") from exc
        keys = " ".join(f"x{x} {y}" for x, y in points)
        curves.append(channel + " {curve " + keys + "}")
    return "\n".join(curves)


def analyze(node):
    plate, clean = node.input(1), node.input(2)
    if plate is None or clean is None:
        raise ValueError("Connect plate and degrained plate.")

    def geometry(image):
        fmt = image.format()
        return fmt.width(), fmt.height(), fmt.pixelAspect()

    if geometry(plate) != geometry(clean):
        raise ValueError("Plate and degrained plate formats must match.")
    samples = int(node["sample_count"].value())
    if not 1 <= samples <= 1024:
        raise ValueError("Use 1–1024 brightness samples.")
    frames = frames_for(
        node,
        max(plate.firstFrame(), clean.firstFrame()),
        min(plate.lastFrame(), clean.lastFrame()),
    )
    if not node["sampled_analyze"].enabled():
        return
    classic = node["analyze"]
    if not classic.enabled():
        return
    node["sampled_analyze"].setEnabled(False)
    classic.setEnabled(False)
    try:
        task = nuke.ProgressTask("DasGrain • Analyze sampled")
        method = node["analysis_method"].value()
        with node:
            result = robust_measure(node, frames, samples, task, method)
            if result is None or task.isCancelled():
                return
            # One knob change synchronizes both ColorLookups via Sampler1.
            # Nothing touches the artist's curves until all channels succeed.
            lut = node.node("Sampler1")["lut"]
            old = lut.toScript()
            try:
                lut.fromScript(result)
            except Exception:
                lut.fromScript(old)
                raise
            task.setProgress(100)
    finally:
        classic.setEnabled(True)
        node["sampled_analyze"].setEnabled(True)
