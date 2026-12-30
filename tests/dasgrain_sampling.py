"""Run with Nuke -t in an empty session. Uses only synthetic inputs."""

import re
import sys
import tempfile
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
    assert group["analyze"].enabled() and group["sampled_analyze"].enabled()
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
        exec(group["sampled_analyze"].value(), {"nuke": nuke})  # noqa: S102 - local test artifact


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


def sampled_analysis():
    base = nuke.nodes.Constant(first=0, last=9)
    clean = nuke.nodes.Expression(
        inputs=[base],
        expr0="(x+.5)/width",
        expr1="(y+.5)/height",
        expr2=".5+frame/100",
        expr3="x>=width/2",
    )
    plate = nuke.nodes.Expression(inputs=[clean])
    for i, c in enumerate("rgb"):
        plate["expr" + str(i)].setValue(
            f"{c}+(frame==7?.04:.01)*(random(x+{i},y+frame)-.5)"
        )
    separate_mask = nuke.nodes.Expression(inputs=[base], expr3="x<width/2")
    g = setup(NEW, [clean, plate, clean, separate_mask])
    g["number_of_frames"].setValue(10)
    g["sample_count"].setValue(20)
    assert g["analysis_method"].value() == "Balanced"
    g["sampled_analyze"].execute()
    assert all(" x" in curve for curve in luts(g))

    def keys(index):
        text = luts(g)[0].splitlines()[index]
        return [float(v) for v in re.findall(r"x([-+.0-9eE]+)", text)]

    first = None
    for mode in ("Quick", "Balanced", "Quick"):
        g["analysis_method"].setValue(mode)
        invoke(g)
        blue = keys(2)
        assert abs(blue[0] - 0.5) < 1e-5 and abs(blue[-1] - 0.59) < 1e-5, blue
        if mode == "Quick":
            if first is not None:
                assert first == luts(g)
            first = luts(g)
        assert g.node("CleanProbe")["temp_expr0"].value() == "-99999"
        assert nuke.frame() == 2
    g["analysis_mask"].setValue("rgba.alpha")
    for inverted in (False, True):
        g["invert_1"].setValue(inverted)
        invoke(g)
        red = keys(0)
        assert min(red) > 0.5 if inverted else max(red) < 0.5, red
    saved = luts(g)
    with patch.object(nuke, "ProgressTask") as progress:
        progress.return_value.isCancelled.side_effect = [False, False, True]
        invoke(g)
        assert progress.return_value.isCancelled.call_count == 3
    assert luts(g) == saved and g.node("CleanProbe")["temp_expr0"].value() == "-99999"
    if nuke.NUKE_VERSION_MAJOR == 15:
        scratch = g.node("ProbeRequest")["intensitydata"]
        initial = scratch.toScript()
        with patch.object(nuke, "execute", side_effect=RuntimeError("Read failure")):
            expect_failure(g, RuntimeError)
        assert scratch.toScript() == initial and not scratch.isAnimated()
    # A missing source frame must not be mistaken for an empty mask.
    with tempfile.TemporaryDirectory() as work:
        path = str(Path(work) / "plate.%04d.exr")
        writer = nuke.nodes.Write(
            inputs=[plate],
            file=path,
            file_type="exr",
            raw=True,
            datatype="32 bit float",
        )
        nuke.execute(writer, 1, 2)
        nuke.execute(writer, 4, 4)
        nuke.delete(writer)
        read = nuke.nodes.Read(
            file=path, first=1, last=4, origfirst=1, origlast=4, raw=True
        )
        g.setInput(1, read)
        g["number_of_frames"].setValue(0)
        g["additional_frames"].setValue("1-4")
        expect_failure(g, RuntimeError)
        assert nuke.frame() == 2
        g["additional_frames"].setValue("1,2,4")
        invoke(g)
        assert luts(g) != saved
        g.setInput(1, plate)
        nuke.delete(read)
    print("PASS missing masked frame rejected and retry")
    g.setInput(3, None)
    expect_failure(g)
    g["analysis_mask"].setValue("none")
    g["number_of_frames"].setValue(0)
    for frame in (0, 7, 0):
        g["additional_frames"].setValue(str(frame))
        invoke(g)
        assert abs(keys(2)[0] - (0.5 + frame / 100)) < 1e-5, keys(2)
        level = float(luts(g)[0].splitlines()[2].rstrip("}").split()[-1])
        assert abs(level - (0.01 if frame == 7 else 0.0025)) < 0.00025, (frame, level)
    g.setInput(1, clean)
    expect_failure(g)
    nuke.delete(g)
    print(
        "PASS stratified analysis, first frame 0, held values, repeated fits, masks, cancel, empty residual",
        flush=True,
    )


# Ensure this test exercises the self-contained Python path in a configured GUI.
with patch.dict(sys.modules, {"NST_DasGrainNative": None}):
    sampled_analysis()
