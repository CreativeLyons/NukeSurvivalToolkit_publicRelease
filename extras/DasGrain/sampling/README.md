# Sampled RGB response

**Analyze sampled** shares the plate, degrain, frame controls, sample count and optional mask with the original Analyze button. Both write the same editable RGB curves. The original button keeps its full-frame method. The new button is embedded in the Group and requires no installation.

Start with Balanced. Quick, Balanced and Detailed aim for 12,000, 32,000 and 128,000 pixels across the selected frames. The per-frame count is bounded to 256–65,536 positions and to the available pixels. Select up to 512 distinct frames and 1–1,024 brightness bins. Thin masks and narrow exposure ranges can miss the sample grid. For more coverage try Detailed, select other frames or return to full-frame analysis.

The grid uses one randomized scanline in each band and one jittered x coordinate in each column. The seed depends on the frame. The clean and residual probes read all channels at those coordinates. Their temporary request expressions keep successive frames distinct on cached inputs. A one-pixel request resets errors left by a previous failed read. Nuke 15 needs the request on every selected frame to clear cached channel selections. After sampling, both input trees are checked for errors before a masked frame can be treated as empty.

The fitter uses a signed logarithmic axis to keep resolution near black. It merges weakly supported bins, subtracts a weighted median residual and caps extreme deviations. This reduces contamination from missed detail or a biased degrain. The estimate stays in mean absolute deviation units. Rising pools descending steps by weight, while Measured keeps dips that may reflect highlight roll-off. The latter can trigger the original curve warning. Review the result on the Adjust tab.

## Maintenance

Edit the readable Python here and run the following from the repository root. Set NUKE to a licensed Nuke executable. The last check needs a fresh, empty process.

```sh
python3 extras/DasGrain/sampling/embed.py
python3 extras/DasGrain/sampling/embed.py --check
python3 extras/DasGrain/sampling/test_response.py
"$NUKE" --safe -i -t -m 2 "$PWD/tests/dasgrain_sampling.py"
```

As an extension point, a session can explicitly import a version 1 `NST_DasGrainNative` module. The Group checks only already loaded modules. Its `measure` function returns curve text, `None` on cancellation or `NotImplemented` to continue with the embedded Python code. A read or fit error leaves the previous curves intact.
