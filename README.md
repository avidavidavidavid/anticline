<p align="center">
  <img src="docs/images/benchy-smooth-roof.gif" alt="Anticline's Preview: a Benchy whose cabin roof is printed as one smooth curved layer, coloured by bead height" width="100%">
  <br><sub>A Benchy's cabin roof, printed as one smooth surface instead of a staircase. 3DBenchy by Creative Tools.</sub>
</p>

<h1 align="center">Anticline</h1>

<p align="center">
  <b>Non-planar 3D printing for the printer you already have.</b><br>
  Layers that bend to the surfaces you choose, blend back to flat, and never hit the toolhead.
</p>

<p align="center">
  <a href="https://github.com/avidavidavidavid/anticline/releases"><img alt="Release: 0.1.0b6 beta" src="https://img.shields.io/badge/release-0.1.0b6%20beta-e07a2f"></a>
  <a href="LICENSE"><img alt="Licence: AGPL-3.0-or-later" src="https://img.shields.io/badge/licence-AGPL--3.0--or--later-1f4e79"></a>
  <img alt="Python 3.13" src="https://img.shields.io/badge/python-3.13-3776ab">
  <img alt="Platform: Windows" src="https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-57606a">
</p>

<p align="center">
  <a href="https://github.com/avidavidavidavid/anticline/releases">Download</a> ·
  <a href="docs/quickstart.md">Quick start</a> ·
  <a href="docs/README.md">Docs</a> ·
  <a href="CONTRIBUTING.md">Contributing</a>
</p>

---

> **anticline** *(noun)*: an arch of stratified rock in which the layers bend downward in opposite directions from the crest. *(Merriam-Webster)*

For several of my projects, I've wanted to 3D print smooth, non-planar features. The tolerances and mechanical properties of traditional prints, with flat layers stacked along the Z axis, are less than ideal in many cases. The open-source options I found lacked the blending modes and user interface I was looking for. So one cold December day, home sick with a high fever, Claude and I set about building what became Anticline.

Ordinary slicers cut a part into flat layers, so every gentle slope and curved top comes out as a staircase. Anticline lets the layers **bend**: you pick any surface, such as a sloped roof, a dome, or even a wave through the middle of a part, and the layers blend smoothly from flat into that shape and back out again. The surface prints as one continuous skin, on a normal, off-the-shelf 3-axis FDM printer.

## Highlights

- **Layer fields, not layer planes.** Full non-planarity by design. Every layer is a surface of one field. Walls, infill, skins and even supports are all cut by the same field, so nothing assumes flat layers.
- **Anchors anywhere.** Make a top face an anchor, or drop a separate surface *inside* a part. The layers land exactly on it, then they return to flat, fade out at the top, or keep its shape.
- **Toolhead-aware.** Each supported printer has a measured clearance cone for collision detection. Slopes the nozzle can't reach are refused before export, and a safety check runs on every toolpath.
- **Honest flow.** Curved layers only ever get thinner than your layer height, never thicker. Extrusion is computed from the true local gap under every move.
- **Wave overhangs and modern supports.** Overhangs can print as concentric waves instead of sagging bridges. Grid and tree supports are built as 3D bodies and cut by the part's own curved layers (experimental).
- **No CAD needed for the curve.** Add a tilted plane, wave, dome, barrel, saddle or ripple surface in one click, fitted over your part and kept under your printer's slope limit. It stays editable in the project, and exports as a smooth STEP surface if you want it in CAD.
- **CAD-native.** Imports STEP, IGES and BREP directly (via OpenCascade), as well as STL, OBJ and 3MF. Untrusted files are parsed in a separate worker process.
- **Readable Python.** A typed, tested Python 3.13 codebase (strict mypy, over 3,300 tests) with a headless core you can script, plus a CLI.
- **Vibe-coding friendly.** The norms and context an AI agent needs are all in the repo ([AGENTS.md](AGENTS.md), [CLAUDE.md](CLAUDE.md), the [ADRs](docs/adr/README.md)), so outside agentic contributions can be just as high quality as hand-written ones, and they're reviewed the same way.

## Blending modes

Each anchor chooses what happens above and below it. These sections are computed by the slicer itself: each line is one printed layer through an 18 mm pillar with a wave-shaped anchor at half height.

<p align="center">
  <img src="docs/images/blend-modes.svg" alt="Four vertical sections through a pillar: blend to flat, fade to top, continue to top and fade from bottom" width="100%">
</p>

| Mode | What the layers do |
|---|---|
| **Blend to flat** (default) | Bend into the anchor over the shortest safe distance, then straighten out again above it. |
| **Fade to top** | Stay curved and flatten gradually all the way to the top of the part. |
| **Continue to top** | Keep the anchor's exact shape, one layer height apart, up to the top. |
| **Fade from bottom** | Start bending from the very first layer, so the whole part below eases into the anchor. |

Anchors can also blend straight into the next anchor above them. See [ADR-0010](docs/adr/0010-blending-strategy.md) and [ADR-0013](docs/adr/0013-before-anchor-modes.md) for the details.

<table>
  <tr>
    <td width="50%"><img src="docs/images/preview-angled-anchor.png" alt="Preview of a pillar with an angled anchor, cut halfway up"></td>
    <td width="50%"><img src="docs/images/preview-wave-anchor-close.png" alt="Close-up preview of the wave anchor, coloured by bead height"></td>
  </tr>
  <tr>
    <td align="center"><sub>An angled anchor: the layers tilt into the slope and level out again.</sub></td>
    <td align="center"><sub>Colour by bead height: purple layers are thinned to follow the curve.</sub></td>
  </tr>
</table>

## Status

**Beta (0.1.0b6).** Anticline prints real parts, but expect some bugs. Check every preview before you send it to a printer, and report quality issues (with pictures please!) if you run into any.

| Printer | Status |
|---|---|
| Bambu Lab A1 mini | Reference printer: tested most |
| Bambu Lab P1S | Tested |
| Qidi Plus 4 | Tested |
| Bambu Lab H2D | Slicing and preview only, no export yet |
| Other printers | **Untested drafts** for 26 more printers (Bambu, Prusa, Creality, Snapmaker and Qidi) in [`spikes/printer_profiles/`](spikes/printer_profiles/), coming to the app soon. Measure your toolhead clearance ([how we measured the A1 mini](docs/machine/a1-mini-clearance.md)) before printing non-planar parts<sup>\*</sup> |

<sup>\*</sup> Please share any measurements or printer profiles you make and test in a GitHub issue with the `enhancement` label, and they'll be included in upcoming releases!

- **Operating system:** Windows 10 and 11. Linux and macOS are untested. The dependencies publish wheels for them, so reports are welcome.
- **Printers tab:** shows the web page of a Klipper printer (Fluidd or Mainsail) inside the app. Enter the printer's IP address there or in the printer settings. It uses Microsoft Edge WebView2, so Windows only.
- **In development:** fin supports, and a fix for wave overhangs on gently sloped undersides. Features that are still in development are labelled in the app.
- **Feature status** is tracked in [FEATURES.md](docs/FEATURES.md), print quality issue by issue in [print-quality.md](docs/test-prints/print-quality.md), and the plan in [PLAN.md](docs/PLAN.md).

## Get started

**Windows.** Download the installer (`Anticline-<version>-setup-win64.exe`) from [Releases](https://github.com/avidavidavidavid/anticline/releases) and run it: per-user, no admin prompt, Start menu, `.anticline` file association, clean uninstall. It isn't code-signed yet, so Windows may say the app is unrecognised (**More info → Run anyway**). A portable zip is there too. When it starts, the app asks GitHub at most once a day whether there is a newer version, and tells you; it sends only its own name and version (GitHub sees your IP address, as any website does), downloads nothing, and can be switched off in Preferences. The [quick start](docs/quickstart.md) walks through a first print.

**From source.** Install [uv](https://docs.astral.sh/uv/), which fetches Python 3.13 by itself, then:

```
git clone https://github.com/avidavidavidavid/anticline.git
cd anticline
uv sync
uv run anticline
```

**Headless.** Slice a saved project from the command line. It runs the same safety checks as the app:

```
uv run anticline slice project.anticline -o out.gcode
```

A project with several build plates: `--plate 2` slices the second one, `--all-plates` writes one file per plate.

## How it works

Anticline treats the layers as iso-surfaces of a **layer field** rather than as planes ([ADR-0005](docs/adr/0005-layer-field-and-sequence-toolpaths.md)). You mark **anchor** surfaces. The field is laid out so the layers reach each anchor exactly, blend between anchors and flat layers within the limits of the layer height, and stay within what the toolhead can follow. Every feature is then cut from that one field, supports included ([ADR-0019](docs/adr/0019-supports-cut-by-the-layer-field.md)). The toolpath is one ordered sequence of moves; a layer number is only a label.

<p align="center">
  <img src="docs/images/preview-build.gif" alt="The Preview stepping through the wave pillar: flat layers, then curved layers bending into the wave" width="100%">
</p>

Start with the [architecture overview](docs/architecture/overview.md), the [slicing pipeline](docs/architecture/slicing-pipeline.md) and the [glossary](docs/glossary.md). Every expensive decision is written down in the [decision records](docs/adr/README.md).

## Contributing

Contributions are welcome: code, tests, docs, printer profiles and test prints. Read [CONTRIBUTING.md](CONTRIBUTING.md) to get set up. In short: `uv sync`, enable the pre-commit hook, and open a pull request from a `feat/…` or `fix/…` branch. First-time contributors sign the [CLA](CLA.md) through a bot on their first pull request. Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).

Found a security problem? Please report it privately, as described in [SECURITY.md](SECURITY.md).

```
uv run pytest -m "not slow"   # the fast tests (what the hook runs)
uv run pytest                 # everything
uv run ruff check . ; uv run mypy
```

## Prior art and thanks

Anticline builds on published work by others: the non-planar slicing research of CurviSlicer, QuickCurve and Ahlers' non-planar Slic3r, and the wave overhang method of Andersons, Sanchez and Vaneker (University of Twente, 2026). Its brim follows OrcaSlicer's design, and the tree-support work studied OrcaSlicer's and Bambu Studio's. Anticline's code is its own. Anything borrowed is logged in [THIRD_PARTY.md](THIRD_PARTY.md), and the research notes are in [docs/research/](docs/research/). Also, thanks to Anthropic for such a lovely project partner.

AI Usage note: Claude wrote most of the code, under my direction and review.

I don't use AI for art as a hard rule: the logo is drawn by hand.

## Licence

The code is licensed under [AGPL-3.0-or-later](LICENSE). The test models in [`3d_models/`](3d_models/LICENSE.md) are licensed under CC BY 4.0.
