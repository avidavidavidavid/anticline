# Anticline quick start (beta)

Anticline is a slicer for FDM 3D printers whose layers don't have to be flat: they can blend from flat up to a curved surface you choose, so curved tops print smooth instead of stair-stepped. It is a **beta**: expect rough edges, and check every print's preview before you send it to a printer.

## Install
1. Unzip the folder anywhere (for example `Documents\Anticline`). Keep everything in it together.
2. Run `Anticline.exe`. Windows may warn that the app is unrecognised (the build isn't code-signed yet): choose **More info → Run anyway**.

## Slice something
1. **Pick a printer** at the top of the left panel: Bambu Lab A1 mini (best tested), Bambu Lab P1S or Qidi Plus 4.
2. **Import a model:** drag a STEP, STL, OBJ, IGES or BREP file onto the window, or use the import button. STEP keeps the CAD faces, which you need for non-planar work.
3. **Place it:** click the part to get the move/rotate/scale handles. *Lay flat* picks the face that should sit on the bed.
4. **Slice:** Slice plate (Ctrl+R). The Preview tab shows every move; scroll to step through layers, and the box at the top right shows the print time and filament.
5. **Export:** Export G-code (Ctrl+E), then print from an SD card or send it with your printer's own software.

## Non-planar layers
- Give the part a curved top: select it, arm the **anchor face** tool, and click the faces the layers should follow (they turn amber). A separate surface body can also be an anchor (set its role to Anchor).
- **No surface in your model?** Select the part and use **Add surface** in the plate toolbar: a tilted plane, wave, dome, barrel, saddle or ripple, fitted over the part. Tune its shape in the selection card (it shows the steepest slope against your printer's limit), and **Export STEP** if you want it in CAD.
- The **After anchor** and **Before anchor** settings choose how the layers blend away from the surface (back to flat, fade to the top, and so on).
- Too steep a surface for your printer's nozzle is refused with a message naming the anchor: printers can only tilt layers a little (about 12° on the A1 mini) before the nozzle hits the part.

## Supports and brim
- **Process → Support → Enable supports**, then a pattern:
  - **Grid:** columns with a dense top.
  - **Tree:** branches.
  - **Fin:** thin walls bridged by wave overhangs. This one is new and experimental.
- Supports currently start from the bed only. Tree supports on a part with an anchor are skipped, and the preview says so.
- **Process → Adhesion → Brim type:** outer brim or mouse ears.

## When something goes wrong
- Click the logo (top left) or press **Ctrl+Shift+B** to **Report a bug**: it saves your description, the app version and the recent log as a text file in your user folder. Attach that file to a new issue at https://github.com/avidavidavidavid/anticline/issues (look through it first; it contains your file names and settings).
- Logs are in `%LOCALAPPDATA%\Anticline\logs`. Your settings and presets are in `%APPDATA%\Anticline`.

## Known limits of this build
- Export is checked for collisions and machine limits; if it refuses, the message says why. Don't work around it.
- Non-planar export to the P1S is blocked until its nozzle clearance is measured. The Qidi Plus 4's clearance is an estimate.
- Wave overhangs work on flat layers only.
- No code signing, no installer and no automatic updates yet.

Anticline is free software under the GNU AGPL v3.0 or later.
