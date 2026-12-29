"""Run with Nuke -t in an empty session. Requires oiiotool on PATH."""

import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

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


def pixels(folder, group, label, frame):
    filename = folder / (label + ".exr")
    write = nuke.nodes.Write(
        inputs=[group],
        file=str(filename),
        file_type="exr",
        channels="rgba",
        datatype="32 bit float",
        raw=True,
    )
    try:
        nuke.execute(write, frame, frame)
        assert not write.treeHasError(), (label, frame)
    finally:
        nuke.delete(write)
    stats = oiio("--stats", filename)
    for name in ("NanCount", "InfCount"):
        values = re.search(name + r": ([0-9 ]+)", stats)
        assert values and not any(map(int, values[1].split())), (label, stats)
    return filename


def oiio(*args):
    tool = os.environ.get("OIIOTOOL") or shutil.which("oiiotool")
    if not tool:
        raise RuntimeError("Install OpenImageIO or set OIIOTOOL before running.")
    run = subprocess.run(
        [tool, "--threads", "2", *map(str, args)],
        text=True,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    if run.returncode:
        raise AssertionError(run.stdout)
    return run.stdout


def same(a, b):
    oiio("--fail", "0", "--warn", "0", a, b, "--diff")


def read_pixels(path):
    return [
        tuple(map(float, line.split(": ", 1)[1].split()))
        for line in oiio("--dumpdata", path).splitlines()
        if "Pixel (" in line
    ]


def mask_test(folder):
    clean = image("CleanMaskTest", [".1", ".1", ".1", "1"])
    plate = image("PlateMaskTest", [".11", ".1", ".1", "1"])
    external = image("SourceMaskTest", ["0", ".01", "0", "1"])
    mask = image("SoftMask", ["(x+.5)/width", "0", "0", ".3"])
    g = setup(NEW, [clean, plate, clean, mask, external])
    g.node("Sampler1")["lut"].fromScript(
        "\n".join(f"{c} {{curve x0 0.01 x1 0.01}}" for c in ("red", "green", "blue"))
    )
    g["mask_mix"].setValue("Equal power")
    g["external_grain"].setValue(True)
    g["output"].setValue(3)
    g["replace_mask"].setValue("rgba.red")
    for inverted in (False, True):
        g["invert_mask_1"].setValue(inverted)
        values = read_pixels(pixels(folder, g, "mix", 1))
        assert len(values) == 256 * 160
        for index, (r, green, b, a) in enumerate(values):
            t = (index % 256 + 0.5) / 256
            if inverted:
                t = 1 - t
            # Orthogonal unit signals isolate the actual two mask coefficients.
            assert (
                abs(math.hypot(r, green) - 0.01) < 1e-6
                and abs(green / (r + green) - t) < 1e-5
            ), (t, values[0], values[127], values[255])
    # Correlated inputs must preserve a constant shared offset in Linear.
    g["mask_mix"].setValue("Linear")
    external["expr0"].setValue(".01")
    external["expr1"].setValue("0")
    same_offset = read_pixels(pixels(folder, g, "linear", 1))
    assert len(same_offset) == 256 * 160
    assert all(
        abs(r - 0.01) < 1e-6 and abs(green) < 1e-6 for r, green, b, a in same_offset
    )
    nuke.delete(g)
    print(
        "PASS linear offset and variance through a 256-step red-channel replacement mask and inverse",
        flush=True,
    )


def patch_tests(folder, fork):
    import statistics

    fork["scatter_mode"].setValue("Patch blend")
    scatter = fork.node("VoronoiScatter")
    kernel = scatter.node("PatchScatter")
    # Use a smaller box than Classic permits and a non-square source region.
    fork["box"].setValue([90, 50, 146, 101])
    fork["sample_frame"].setValue(2)
    fork["cell_size"].setValue(128)
    for blend, amp in ((0, 0), (2, 0), (5, 9)):
        fork["edge_blend_size"].setValue(blend)
        fork["amplitude"].setValue(amp)
        probe = read_pixels(pixels(folder, fork, "patch_probe", 3))
        assert len(probe) == 256 * 160
        assert all(abs(r) < 1e-6 and abs(g - 1) < 1e-5 for r, g, b, a in probe), (
            blend,
            min(probe),
            max(probe),
        )
    source = fork.input(4)
    cropped = nuke.nodes.Crop(inputs=[source], reformat=False)
    cropped["box"].setValue([1, 1, 50, 45])
    fork.setInput(4, cropped)
    assert not scatter.node("error")["expression"].value(), scatter.node("SourceArea")[
        "box"
    ].value()
    fork.setInput(4, source)
    nuke.delete(cropped)
    fork["box"].setValue([0, 0, 6, 6])
    assert not scatter.node("error")["expression"].value()
    fork["box"].setValue([12, 10, 224, 142])
    fork["sample_frame"].setValue(2)
    fork["cell_size"].setValue(40)
    fork["amplitude"].setValue(0)
    fork["edge_blend_size"].setValue(2)
    external = image(
        "Correlated",
        [".003+0.01*(random(x,y+frame)-.5)"] * 2
        + ["0.01*(random(x,y+frame+1000)-.5)", "1"],
    )
    fork.setInput(4, external)
    cpu = pixels(folder, fork, "patch", 1)
    values = read_pixels(cpu)
    nuke.clearRAMCache()
    same(cpu, pixels(folder, fork, "patch_again", 1))
    fork["overlay"].setValue(True)
    marked = read_pixels(pixels(folder, fork, "seam", 1))
    fork["overlay"].setValue(False)
    assert len(values) == len(marked) == 256 * 160
    assert all(abs(r - g) < 1e-6 for r, g, b, a in values)
    seam, interior = [], []
    for pix, mark in zip(values, marked):
        (seam if mark[0] - pix[0] > 0.04 else interior).append(pix[0])
    assert 0.1 < len(seam) / len(values) < 0.3
    assert abs(statistics.mean(seam) - statistics.mean(interior)) < 0.00012
    ratio = statistics.pstdev(seam) / statistics.pstdev(interior)
    assert 0.95 < ratio < 1.05, ratio
    assert 0.0028 < statistics.pstdev(interior) < 0.003
    other = read_pixels(pixels(folder, fork, "patch_other", 2))
    corr = statistics.correlation([p[0] for p in values], [p[0] for p in other])
    assert abs(corr) < 0.08, corr
    print(
        "PASS Patch blend, box, hold, RGB, seam/interior std ratio",
        round(ratio, 5),
        "frame correlation",
        round(corr, 5),
        flush=True,
    )
    if nuke.GUI:
        for amp in (0, 5):
            fork["amplitude"].setValue(amp)
            fork["useGPUIfAvailable"].setValue(False)
            cpu = pixels(folder, fork, "cpu_patch", 2)
            fork["useGPUIfAvailable"].setValue(True)
            assert (
                kernel["useGPUIfAvailable"].value()
                and kernel["gpuName"].value() != "Not available"
            )
            nuke.clearRAMCache()
            gpu = pixels(folder, fork, "gpu_patch", 2)
            diff = oiio(cpu, gpu, "--sub", "--abs", "--printstats")
            print("PATCH GPU", kernel["gpuName"].value(), amp, diff[:285], flush=True)
            oiio("--fail", "0.00001", "--warn", "0.00001", cpu, gpu, "--diff")
    fork["useGPUIfAvailable"].setValue(False)


clean = image(
    "Clean", ["(x+.5)/width", "(y+.5)/height", "0.1+0.5*(x+y)/(width+height)", "1"]
)
plate = nuke.nodes.Expression(inputs=[clean], name="Plate")
for i, c in enumerate("rgb"):
    plate["expr" + str(i)].setValue(f"{c}+({c}+0.1)*(random(x+frame*11,y+{i})-0.5)*0.1")

fork = setup(NEW, [clean, plate, clean])
assert fork["scatter_mode"].value() == "Classic Voronoi"
assert fork["mask_mix"].value() == "Classic"
assert fork["edge_blend_size"].value() == 0
fork["scatter"].setValue(True)
fork["replace_mask"].setValue("none")
fork.node("Sampler1")["lut"].fromScript(
    "\n".join(f"{c} {{curve x0 0.01 x1 0.01}}" for c in ("red", "green", "blue"))
)
with tempfile.TemporaryDirectory() as output:
    folder = Path(output)
    # Compare the unchanged defaults with the actual 1.8 Group. A caller
    # without Git history can pass an exported copy via DASGRAIN_REFERENCE.
    if "DASGRAIN_REFERENCE" in os.environ:
        reference = Path(os.environ["DASGRAIN_REFERENCE"])
    else:
        reference = folder / "base.nk"
        reference.write_bytes(
            subprocess.check_output(
                [
                    "git",
                    "show",
                    "b6ebfa3e88fb8cd00d02bd3f5e74b83da2978d9e:NukeSurvivalToolkit/gizmos/NST_DasGrain.gizmo",
                ],
                cwd=NEW.parent,
            )
        )
    original = setup(reference, [clean, plate, clean])
    original["scatter"].setValue(True)
    original.node("Sampler1")["lut"].fromScript(fork.node("Sampler1")["lut"].toScript())
    ramp = image("Ramp", ["(x+.5)/width", "0", "0", "1"])
    for group in (original, fork):
        group.setInput(3, ramp)
        group["replace_mask"].setValue("rgba.red")
    for blend in (0, 2):
        for group in (original, fork):
            group["edge_blend_size"].setValue(blend)
        nuke.clearRAMCache()
        baseline = pixels(folder, original, "baseline", 3)
        nuke.clearRAMCache()
        same(baseline, pixels(folder, fork, "classic", 3))
    print("PASS Classic Voronoi with a soft mask at 0 and 2 px")
    fork["replace_mask"].setValue("none")
    fork["edge_blend_size"].setValue(0)
    fork["scatter_mode"].setValue("Fast Voronoi")
    a = pixels(folder, fork, "fast", 1)
    nuke.clearRAMCache()
    same(a, pixels(folder, fork, "repeat", 1))
    # Red is a sentinel outside a small box. Green verifies the correct
    # input and hold frame actually made it through the replacement path.
    fork["useGPUIfAvailable"].setValue(False)
    fork["amplitude"].setValue(0)
    fork["box"].setValue([90, 50, 146, 101])
    fork["sample_frame"].setValue(2)
    fork["external_grain"].setValue(True)
    fork.setInput(
        4, image("Probe", ["x<90 || y<50 || x>=146 || y>=101", "frame==2", "0", "1"])
    )
    fork.node("Sampler1")["lut"].fromScript(
        "\n".join(f"{c} {{curve x0 0.01 x1 0.01}}" for c in ("red", "green", "blue"))
    )
    fork["output"].setValue(3)
    for blend in (0, 1, 3):
        fork["edge_blend_size"].setValue(blend)
        stats = oiio("--stats", pixels(folder, fork, "probe", 3))
        maxima = re.search(r"Stats Max: ([0-9. ]+)", stats)
        assert maxima and list(map(float, maxima[1].split()))[:2] == [0, 1], stats
    fork["edge_blend_size"].setValue(100000)
    scatter = fork.node("VoronoiScatter")
    assert scatter.node("TimeBlur1")["divisions"].value() <= 256
    assert not scatter.node("error")["expression"].value()
    fork["edge_blend_size"].setValue(0)
    fork["cell_size"].setValue(0)
    assert not scatter.node("error")["expression"].value()
    assert scatter.node("VoroNoise")["VoroNoise_Frequency"].value() == 0
    fork["cell_size"].setValue(40)
    print("PASS sample box, held frame, invalid scatter guards", flush=True)
    patch_tests(folder, fork)
    mask_test(folder)
