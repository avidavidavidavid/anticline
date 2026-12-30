# Anticline quick start (beta)

Anticline is a slicer for FDM 3D printers whose layers don't have to be flat: they can blend from flat up to a curved surface you choose, so curved tops print smooth instead of stair-stepped. It is a **beta**: expect rough edges, and check every print's preview before you send it to a printer.

## Install
1. Download `Anticline-<version>-setup-win64.exe` from [Releases](https://github.com/avidavidavidavid/anticline/releases) and run it. It installs for your user only (no admin prompt), adds a Start-menu entry, opens `.anticline` projects on double-click, and appears in **Settings → Apps** for uninstalling. Installing a newer version upgrades in place.
2. Windows may warn that the app is unrecognised, because the build isn't code-signed yet: choose **More info → Run anyway**. Signing is on the way; even signed, a new app can still get this prompt for a few weeks while Windows builds trust in it.
3. Prefer no installer? The `Anticline-<version>-win64.zip` on the same page runs from any folder: unzip it and run `Anticline.exe`.

## Slice something
1. **Pick a printer** at the top of the left panel: Bambu Lab A1 mini (best tested), Bambu Lab P1S or Qidi Plus 4.
2. **Import a model:** drag a STEP, STL, OBJ, IGES or BREP file onto the window, or use the import button. STEP keeps the CAD faces, which you need for non-planar work.
3. **Place it:** click the part to get the move/rotate/scale handles. *Lay flat* picks the face that should sit on the bed.
4. **Slice:** Slice plate (Ctrl+R). The Preview tab shows every move; scroll to step through layers, and the box at the top right shows the print time and filament. More than one plate? Add them with the **Plates** button in the toolbar, drag parts across, and use **Slice all** (the arrow next to Slice plate).
5. **Export:** Export G-code (Ctrl+E), then print from an SD card or send it with your printer's own software.

## Non-planar layers
- Give the part a curved top: select it, arm the **anchor face** tool, and click the faces the layers should follow (they turn amber). A separate surface body can also be an anchor (set its role to Anchor).
- On a mesh (STL), hovering with the anchor face tool shows in pale amber what a click will pick: the click follows the surface across gentle curves, up to your printer's slope limit. Change this under the gear in the top bar (Preferences > Selection).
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

## Balancing a part that spins
1. In Prepare, right-click the part and choose **Balance…**.
2. Click the round hole it spins on. The panel shows its weight and how far its center of mass is off the axis.
3. Choose what may happen to the weight, press **Balance**, compare, and press **Keep**.
- It makes some infill lines thicker and others thinner; the outside doesn't change. You can move, turn and copy the part afterwards. If you tilt or scale it, or change the settings it depends on, slicing tells you to balance it again.
- The numbers are calculated from the lines, not measured, and no test print has confirmed them yet. Check a fast part on a balancer before you use it.

## When something goes wrong
- Click the logo (top left) or press **Ctrl+Shift+B** to **Report a bug**: it saves your description, the app version and the recent log as a text file in your user folder. To report it, press **Save and open GitHub issue…** instead: you get a preview of the issue (with your user name, computer name, addresses and project name removed) that you can edit, and then your browser opens a pre-filled GitHub page; nothing is sent until you press Submit there. You can also attach the saved file to a new issue at https://github.com/avidavidavidavid/anticline/issues (look through it first; it contains your file names and settings).
- Logs are in `%LOCALAPPDATA%\Anticline\logs`. Your settings and presets are in `%APPDATA%\Anticline`.

## Known limits of this build
- Export is checked for collisions and machine limits; if it refuses, the message says why. Don't work around it.
- The P1S prints curved layers up to about 5.5°. The H2D can slice and preview, but not export yet. The Qidi Plus 4's clearance is an estimate.
- Wave overhangs work on flat layers only.
- No code signing yet, and updates are announced but not installed automatically.

Anticline is free software under the GNU AGPL v3.0 or later.
