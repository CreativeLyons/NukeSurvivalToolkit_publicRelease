"""Exercise the native reader directly in a fresh Nuke -t process."""

import math
import sys
from pathlib import Path
from unittest.mock import patch

import nuke

sys.path.insert(0, str(Path(__file__).resolve().parent))
import NST_DasGrainNative as backend

if nuke.root().modified() or nuke.root().name() != "Root" or nuke.allNodes():
    raise RuntimeError("Run in a new empty Nuke terminal process.")

factory = backend.native_factory()
if factory is None:
    raise RuntimeError("Build the library against this Nuke version first.")
nuke.root()["format"].setValue(nuke.addFormat("256 160 1 ReaderTest"))
nuke.root()["first_frame"].setValue(1)
nuke.root()["last_frame"].setValue(4)
nuke.frame(2)
group = nuke.nodes.Group()
group.addKnob(nuke.Enumeration_Knob("curve_shape", "response", ["Rising", "Measured"]))
with group:
    base = nuke.nodes.Constant(first=1, last=4)
    clean = nuke.nodes.Expression(
        inputs=[base],
        name="CleanProbe",
        expr0="x/width",
        expr1="y/height",
        expr2="frame/10",
        expr3="x<width/2",
    )
    residual = nuke.nodes.Expression(inputs=[base], name="GrainProbe")
    for i in range(3):
        residual["expr" + str(i)].setValue(f".01*frame*(random(x+{i},y+frame)-.5)")

    nodes = sorted(n.name() for n in group.nodes())
    undo = nuke.Undo.disabled()
    task = nuke.ProgressTask("DasGrain reader test")

    def read(mask):
        result = backend.measure(group, [1, 3, 4], 20, 32000, task, mask)
        assert sorted(n.name() for n in group.nodes()) == nodes
        assert nuke.Undo.disabled() == undo and nuke.frame() == 2
        return result

    for shape in ("Rising", "Measured"):
        group["curve_shape"].setValue(shape)
        for mask in (0, 1, 2):
            curves = read(mask)
            assert read(mask) == curves
            channels = curves.splitlines()
            assert len(channels) == 3
            red = channels[0].split("{curve ")[1].rstrip("}").split()
            knots = [float(x[1:]) for x in red[::2]]
            if mask == 0:
                assert min(knots) < 0.5 < max(knots)
            elif mask == 1:
                assert max(knots) < 0.5
            else:
                assert min(knots) >= 0.5
            # The blue exposure labels the frame. A uniform signed
            # residual of width .01 * frame has mean |x| of .0025 * frame.
            blue = channels[2].split("{curve ")[1].rstrip("}").split()
            assert len(blue) == 6
            for index, frame in enumerate((1, 3, 4)):
                assert math.isclose(
                    float(blue[2 * index][1:]), frame / 10, abs_tol=1e-6
                )
                assert math.isclose(
                    float(blue[2 * index + 1]), frame * 0.0025, rel_tol=0.07
                )
    with patch.object(nuke, "execute", side_effect=RuntimeError("Interrupted")):
        try:
            read(0)
        except RuntimeError as err:
            assert str(err) == "Interrupted"
        else:
            raise AssertionError("Reader swallowed an interruption")
    assert sorted(n.name() for n in group.nodes()) == nodes
    assert nuke.Undo.disabled() == undo
    assert read(2) == curves
    for payload in (
        "1 3 |0 1|0 1|0 1",
        "1 3 4 |0 1|0 nan|0 1",
        "1 3 4 |1 1 0 1|0 1|0 1",
    ):
        try:
            backend.native_curves(payload, [1, 3, 4], 20)
        except RuntimeError:
            pass
        else:
            raise AssertionError("Invalid native data accepted")
print(
    "PASS RGB amplitudes, disjoint frames, masks, repeat, interruption, cleanup, invalid results"
)
