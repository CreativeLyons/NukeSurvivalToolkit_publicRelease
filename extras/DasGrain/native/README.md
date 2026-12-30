# Optional C++ reader for DasGrain sampled analysis

The sampled button spends most of its time moving individual channel values from Nuke to Python and sorting the measurements. This NDK reader asks for both input rows once per sampled scanline. It fits all three responses locally and returns a frame list and curve knots. The Group rejects incomplete or malformed results and removes the reader before applying its editable RGB curves.

This is a source-only extra. A stock toolkit installation does not load it. The original full-frame Analyze and regrain graph do not use it. It requires the companion **Analyze sampled** change for integration. The standalone reader test below can run without that change.

## Build and test

Tested with the SDKs inside Apple silicon Nuke 15.0v1 and 17.1v2. From this directory use the installed app matching the target process. The build reads the version and macOS deployment target from that installation.

```sh
APP=/Applications/Nuke17.1v2/Nuke17.1v2.app
NUKE="$APP/Contents/MacOS/Nuke17.1"
./build_macos.sh "$APP" bin
"$NUKE" --safe -i -t -m 2 "$PWD/test_reader.py"
```

This needs Xcode Command Line Tools and a licensed Nuke. For 15.0v1 use its corresponding app and Nuke15.0 executable. The output is a local ad hoc signed dylib. Use a fresh Nuke process after rebuilding a loaded library. Other builds and platforms have not been qualified.

With the companion sampling files present you can also run `python3 test_fit.py` with a C++17 compiler and Python 3.10 or later. This compares the grid, weights, response and rejection cases to the Python implementation.

## Try it in one GUI session

From the Nuke Script Editor, explicitly import the module from your trusted build directory. Adjust the path for your checkout.

```python
import sys
sys.path.insert(0, "/path/to/NukeSurvivalToolkit_publicRelease/extras/DasGrain/native")
import NST_DasGrainNative
```

Use **Analyze sampled**. The module looks for the matching library in its adjacent `bin` directory only when called. An already registered compatible Op is reused. A missing build returns control to Python. A library that exists but cannot be loaded stops the operation with the previous curves intact. Restart without importing the module to return to Python.

Opening and rendering the saved comp requires no library. There is no menu change, binary payload or automatic installation. The public API here is version 1. `measure` returns the complete RGB curve script, `None` if cancelled, or `NotImplemented` when the backend is unavailable.
