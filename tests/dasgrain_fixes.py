"""Run with Nuke -t in an empty session. Uses only synthetic inputs."""

import math
from pathlib import Path
from unittest.mock import patch

import nuke

if nuke.root().modified() or nuke.root().name() != "Root" or nuke.allNodes():
    raise RuntimeError("Run in a new empty Nuke terminal process.")

NEW = (
    Path(__file__).resolve().parents[1]
    / "NukeSurvivalToolkit/gizmos/NST_DasGrain.gizmo"
)
nuke.root()["format"].setValue(nuke.addFormat("256 160 1 GrainTest"))
nuke.root()["first_frame"].setValue(1)
nuke.root()["last_frame"].setValue(3)
nuke.frame(2)


def image(name, expressions):
    base = nuke.nodes.Constant(first=1, last=3)
    result = nuke.nodes.Expression(name=name, inputs=[base])
    for i, expr in enumerate(expressions):
        result["expr" + str(i)].setValue(expr)
    return result


def setup(path, inputs):
    for selected in nuke.selectedNodes():
        selected.setSelected(False)
    group = nuke.nodePaste(str(path))
    for i, source in enumerate(inputs):
        group.setInput(i, source)
    group["box"].setValue([12, 10, 224, 142])
    group["sample_frame"].setValue(2)
    group["sample_count"].setValue(6)
    group["number_of_frames"].setValue(3)
    group["useGPUIfAvailable"].setValue(False)
    return group


def luts(group):
    return [
        group.node(name)["lut"].toScript()
        for name in ("Sampler1", "ColorLookup1", "ColorLookup2")
    ]


def clean_state(group):
    for name in ("TimeWarp1", "FrameBlend1"):
        assert group.node(name)["disable"].value()
    assert not group.node("TimeWarp1")["lookup"].isAnimated()
    assert group["analyze"].enabled()
    for name in ("CurveTool_Range", "CurveTool"):
        for key in (
            "minlumapixvalue",
            "maxlumapixvalue",
            "minlumapixdata",
            "maxlumapixdata",
            "intensitydata",
        ):
            assert not group.node(name)[key].isAnimated(), (name, key)


def invoke(group):
    # PyScript_Knob.execute catches callback exceptions in some builds. Use
    # the actual embedded script with its node bound so tests see exceptions.
    with patch.object(nuke, "thisNode", return_value=group):
        exec(group["analyze"].value(), {"nuke": nuke})  # noqa: S102 - local test artifact


def expect_failure(group, expected=ValueError):
    old = luts(group)
    try:
        invoke(group)
    except expected:
        pass
    else:
        raise AssertionError("Invalid analysis unexpectedly succeeded")
    assert old == luts(group)
    clean_state(group)


clean = image(
    "Clean", ["(x+.5)/width", "(y+.5)/height", "0.1+0.5*(x+y)/(width+height)", "1"]
)
plate = nuke.nodes.Expression(inputs=[clean], name="Plate")
for i, c in enumerate("rgb"):
    plate["expr" + str(i)].setValue(f"{c}+({c}+0.1)*(random(x+frame*11,y+{i})-0.5)*0.1")

fork = setup(NEW, [clean, plate, clean])
fork["analyze"].execute()
assert all(" x" in curve for curve in luts(fork))
clean_state(fork)


def check(fork):
    saved = luts(fork)
    fork["sample_count"].setValue(5)
    native = nuke.execute
    calls = []

    def interrupted(*args, **kwargs):
        calls.append(args[0].name())
        if len(calls) == 9:
            raise RuntimeError("Simulated upstream read failure")
        return native(*args, **kwargs)

    with patch.object(nuke, "execute", interrupted):
        expect_failure(fork, RuntimeError)
    assert len(calls) == 9
    with patch.object(nuke, "ProgressTask") as progress:
        progress.return_value.isCancelled.side_effect = [False] * 8 + [True]
        fork["analyze"].execute()
        assert progress.return_value.isCancelled.call_count == 9
    assert saved == luts(fork)
    clean_state(fork)
    fork["sample_count"].setValue(0)
    expect_failure(fork)
    fork["sample_count"].setValue(6)
    fork["number_of_frames"].setValue(0)
    for extra in ("", "99-200000000", "invalid"):
        fork["additional_frames"].setValue(extra)
        expect_failure(fork)
    fork["additional_frames"].setValue("")
    fork["number_of_frames"].setValue(3)
    plate = fork.input(1)
    fork.setInput(1, None)
    expect_failure(fork)
    fork.setInput(1, nuke.nodes.Constant(first=100, last=102))
    expect_failure(fork)
    fork.setInput(1, fork.input(2))
    expect_failure(fork)
    fork.setInput(1, plate)
    with patch.object(nuke, "message") as report:
        fork["troubleshoot"].execute()
        report.assert_called_once()
    fork.node("Sampler1")["lut"].fromScript(
        "\n".join(f"{c} {{curve x0 0.125}}" for c in ("red", "green", "blue"))
    )
    assert all(current != old for current, old in zip(luts(fork), saved))
    fork["analyze"].execute()
    assert luts(fork) == saved
    clean_state(fork)
    print(
        "PASS analysis, retry, failure, cancellation, invalid inputs, Troubleshoot",
        flush=True,
    )


check(fork)
fork["number_of_frames"].setValue(0)
fork["additional_frames"].setValue("1-200000000x2")
invoke(fork)
clipped = luts(fork)
fork["additional_frames"].setValue("1,3")
invoke(fork)
assert luts(fork) == clipped
reports = []
for value in (0.25, 0.01):
    fork.node("Sampler1")["lut"].fromScript(
        "\n".join(
            f"{c} {{curve x0 0.125 x1 {value}}}" for c in ("red", "green", "blue")
        )
    )
    with patch.object(nuke, "message") as report:
        fork["troubleshoot"].execute()
        report.assert_called_once()
        reports.append(report.call_args[0][0])
assert reports[0] != reports[1]
fork["luminance"].setValue(0)
fork.node("Sampler1")["lut"].fromScript(
    "\n".join(f"{c} {{curve x0 0}}" for c in ("red", "green", "blue"))
)
fork["output"].setValue(2)
assert math.isfinite(fork.node("Multiply6")["value"].value()[0])
for channel in ("red", "green", "blue"):
    assert fork.sample(channel, 128.5, 80.5) == 0
print("PASS clipped frames, numeric diagnostics and zero response")

# Distinguish the requested frame from a held result at the playhead.
for i, c in enumerate("rgb"):
    plate["expr" + str(i)].setValue(f"{c}+0.001*frame")
for frame in (1, 3):
    fork["additional_frames"].setValue(str(frame))
    invoke(fork)
    assert nuke.frame() == 2
    for channel in luts(fork)[0].splitlines():
        last_value = float(channel.rstrip("}").split()[-1])
        assert abs(last_value - frame * 0.001) < 1e-6, (last_value, frame)
    clean_state(fork)
print("PASS single-frame amplitudes away from the playhead")
