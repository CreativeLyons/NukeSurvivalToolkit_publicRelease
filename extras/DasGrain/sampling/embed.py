"""Refresh the self-contained Analyze sampled button after editing its source."""

import argparse
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve().parent
GROUP = HERE.parents[2] / "NukeSurvivalToolkit/gizmos/NST_DasGrain.gizmo"


def button():
    code = (HERE / "analyze.py").read_text(encoding="utf-8")
    source = (HERE / "response.py").read_text(encoding="utf-8")
    marker = "from response import fit, positions"
    if code.count(marker) != 1:
        raise ValueError("Check the response import")
    code = code.replace(marker, source)
    wrapped = "def _dasgrain_analyze(node):\n" + textwrap.indent(
        code.strip() + "\n", "    "
    )
    wrapped += "    analyze(node)\n_dasgrain_analyze(nuke.thisNode())\n"
    compile(wrapped, "Analyze sampled", "exec")
    escapes = {"\n": r"\n", "\t": r"\t"}
    return "".join(escapes.get(c, "\\" + c if c in '\\"[{}$' else c) for c in wrapped)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    lines = GROUP.read_bytes().decode("utf-8").splitlines(keepends=True)
    (i,) = [
        i
        for i, line in enumerate(lines)
        if line.startswith(" addUserKnob {22 sampled_analyze ")
    ]
    prefix, separator, _ = lines[i].partition(' T "')
    if not separator:
        raise ValueError("Unrecognized button")
    newline = "\r\n" if lines[i].endswith("\r\n") else "\n"
    lines[i] = prefix + separator + button() + '" +STARTLINE}' + newline
    result = "".join(lines).encode()
    if args.check:
        if result != GROUP.read_bytes():
            raise SystemExit("Rebuild the sampled button with embed.py")
    else:
        GROUP.write_bytes(result)
