# Fin supports: prior art, patent risk, design guidance

Purpose: prior-art and risk survey for the owner's "fin support" idea (thin vertical walls under overhangs, wave-overhang bridging between fins). Point-in-time research, read 2026-12-12. Not legal advice.

## Summary
1. Designed-in fins are established maker practice (Slant 3D video "How to Design Better Support Fins for 3D Printing", Hackaday 2026-09-23, tools `printfins.com` / `gittrahan/support-fins`, a dev.to defensive publication of 2026-10-19). Fins plus a tine/sprue contact are **not novel**.
2. No slicer found generates fins; Cura, Prusa, Orca, S3D and IceSL come close only in pieces. Fins whose spacing is set by a wave-overhang reach, with fin tops as wave seeds, appear **new** (no source found; absence is not proof).
3. Academic work (Dumas 2014, Vanek 2014, Tricard 2020) transfers ideas (bridges on pillars, thin contact, ribs) but none describes fin plus bridging at ring level.
4. Patent risk looks **low to moderate** on the quick pass. Perforated contact is old Stratasys art (US 6,869,559 background, expired). Items to look at closely: US 9,469,057 (3D Systems, active to about 2034, discrete contact points), US 10,775,770 (Autodesk, support walls offset by less than the max bridge distance, active to about 2038), US 9,688,024 (Adobe, thin contact points).
5. Our own estimate: fin 0.8 to 1.2 mm thick (2 to 3 lines at 0.4 mm), H/t of 20 or less for a free-standing fin, stiffeners (T/+) beyond that, spacing about 2 x reach minus margin.
6. Needs follow-up: the Slant 3D transcript (not readable), a proper FTO search by a patent attorney before release, and a print test of buckling and gap values.

Tool limits: web searches here returned model-written summaries. Page claims below are what the fetch tool reported. Anything I could not open in full is marked **unverified**.

## 1. Maker practice

| Source (date read 2026-12-12) | What it says |
|---|---|
| Slant 3D, "How to Design Better Support Fins for 3D Printing", https://www.youtube.com/watch?v=vnn4XeKQobs | Title and channel confirmed via oEmbed (`youtube.com/oembed`). The page and transcript could **not** be read (no transcript text in the fetch). A third-party digest of a related Slant 3D video ("You Don't Use Fins Enough", https://recapio.com/digest/you-don-t-use-fins-enough-by-slant-3d, now closed) is only known through search snippets: tines run horizontal to the bed, thin profile with a thick base, chamfer the bed edge instead of a sharp point. **Unverified**; no numbers confirmed. |
| Hackaday, "Forget Trees, Add Fins To Your 3D Prints Instead", 2026-09-23, https://hackaday.com/2026/09/23/forget-trees-add-fins-to-your-3d-prints-instead/ | Credits Slant 3D for the idea (fins added by hand in CAD). Describes an automatic tool (printfins.com) that bakes fins into the STL. Tines strengthen the join but make removal harder. Gaps inside fins could save material. No dimensions. |
| `gittrahan/support-fins` wiki, https://github.com/gittrahan/support-fins/wiki | Sway-brace tines 6 mm apart; gusset tines at most 2 mm apart; contact tips one line wide; a "breakaway gap" (value not stated); gusset stops 0.2 mm short of a flat ceiling so the first layer bridges onto it; bed pad; gusset at 50 degree underside angle prints without support. Cites Slant 3D's numbers in `docs/FIN-SPEC.md` (**not read**). |
| dev.to "Fin-ally Supported" (shark-fin supports; defensive publication v1.0, 2026-10-19), https://dev.to/open-madscience/fin-ally-supported-363n | Fin 2.4 mm thick at bed tapering to 1.2 mm at top; 30 mm spacing; 4 mm margin; top 1 mm under the part; tooth tips 0.15 mm short, two anchor teeth 0.1 mm into the part; foot crossbar 2 mm x 4 mm; second crossbar if footprint over 100 mm. Self-published, AI-assisted, unreviewed. Section 7 dedicates variations to the public (this is prior art against later patents on those variants, and relevant to us). |
| masukomi, "Manual Support Fins for 3D Printing", 2024-03-11, https://weblog.masukomi.org/2024/03/11/manual-support-fins-for-3d-printing/ | 1 mm and 2 mm thick fins, 1 mm offset from the part, sprues bridge the gap, sprue tip 0.3 to 0.4 mm on a 0.6 mm nozzle (0.2 mm failed to connect), wiggle to snap off, sharp remnants, do not cut holes in fins (artifacts). |
| RepRap wiki "Example DIY Supports 2", https://reprap.org/wiki/Example_DIY_Supports_2 | A 0.50 mm thick fin example (from a search snippet; **unverified**). |
| Bambu forum, "Support Size for 45 degree fins and Seam position", https://forum.bambulab.com/t/support-size-for-45-degree-fins-and-seam-position/246014 | Users report tiny gaps (for example 0.01 mm) between connector and part; a Hackaday commenter says a real gap lets the new filament sit unfused. Gap is a trade-off. Snippet only. |
| Generic guides (Hubs https://www.hubs.com/knowledge-base/supports-3d-printing-technology-overview/, Wevolver) | Bridges over about 5 mm usually need supports; designed ribs are 1.2 to 1.5 mm typical (snippet, **unverified**). |

Typical range from these: fin 1 to 2.4 mm thick, tines 0.3 to 0.4 mm tip, gap 0 to 1 mm, spacing 6 mm (tines) and about 30 mm (fins, for a flat face where the part bridges between).

## 2. Slicer features

| Slicer / feature | Resemblance | Gap to fins + wave bridging |
|---|---|---|
| Cura lines/zigzag, "support wall line count" (https://www.rs-online.com/designspark/cura-support-settings) | Lines pattern is thin walls in one direction; wall count adds a perimeter. | Walls are lateral grid lines, not placed per overhang corner. Z gap and roof are sheet-like. No perforated contact. |
| PrusaSlicer / Orca / Bambu rectilinear, rectilinear-grid, tree (Orca doc: https://www.orcaslicer.com/wiki/print_settings/support/support_settings_advanced.html) | Normal supports are thin lines with a Z gap; tree wall count 0 to 2. | Roof interface is a solid sheet. No spacing derived from bridging reach. Nothing perforated. (PrusaSlicer specifics: **not found**.) |
| Simplify3D custom supports | Manual placement of support columns by the user. | Pillars, not walls. No bridging model. |
| Meshmixer | Tree "struts"; manual edit. | Trees. |
| IceSL "advanced bridge support" (https://icesl.loria.fr/pages/features/advanced-bridge-support/, redirected; text **not read**) | Search summary: optimized small disposable bridge structure; overlap-ratio test instead of angle. | Closest slicer concept to "supports plus bridging" (see Dumas below). Pillars carrying bridges, not fins. |

None generates fins. Closest: IceSL for bridge-on-pillar logic, Autodesk US 10,775,770 for single-bead walls with bridge-limited spacing.

## 3. Academic work

- **Dumas, Hergel, Lefebvre 2014, "Bridging the gap: automated steady scaffoldings for 3D printing", ACM TOG (SIGGRAPH 2014).** https://members.loria.fr/JDumas/publications/scaffoldings/ . Horizontal bridges on thin vertical pillars, little material, stable. Transfers: bridge span limit as a design constraint, stability check during printing. Differs: bridges are filament lines, ours are wave rings and fins are walls.
- **Vanek, Galicia, Benes 2014, "Clever Support", Computer Graphics Forum.** https://diglib.eg.org/handle/10.1111/v33i5pp117-125 . Orientation then progressive tree supports with minimum length, reported about 29 % time and 40 % material savings (snippet). Transfers: a "needs support" point detection and savings metrics for our benchmarks.
- **Tricard, Claux, Lefebvre 2020, "Ribbed Support Vaults", Computer Graphics Forum.** https://diglib.eg.org/handle/10.1111/cgf13750 . Internal rib vaults for hollowed objects, about 2.2 % material of a filled model. Transfers: ribs as a stiff low-material support; rib layout from the geometry. Not external, no contact detaching.
- **"Support slimming" (Hu et al., 2015)** and other thin-wall/perforated-contact papers: **not found or read** in this pass. Open item.
- Stava et al. 2012 ("Stress relief") appears only as a citation; not relevant.

## 4. Patent risk (not legal advice)

Searched with Google Patents pages and USPTO full-text snippets only. No Espacenet search. Status dates come from Google's auto-estimate, which Google says is not a legal conclusion. I read only the first ~100 000 characters of the large pages, so claims 11 and later may be missed (**unverified**).

| Patent | Assignee | Status | Relevance | Concern |
|---|---|---|---|---|
| US 6,869,559 (https://patents.google.com/patent/US6869559B2/en) | Stratasys | Expired (2023-07-17) | "Perforations" (short bead segments at the interface) described as prior art; no claim mentions it. | (b) Perforated contact is old art: free to use. |
| US 5,503,785 (https://patents.google.com/patent/US5503785) | Stratasys | Expired (1996 filing, **expiry date unverified**) | Weak breakable bond between support and part; intermittent release deposition. | Free to use. |
| US 9,469,057 (https://patents.google.com/patent/US9469057B2/en) | 3D Systems | Active, about 2034-11-02, priority 2012-05-18 | Claim 1: support with discrete "fine points" at the contact, printed with a retract-raise-move-lower jump between points; optional columns/curtains below. | (b) Dotted contact. Claim 1 is tied to the jump sequence. Our perforation is "stop/start extrusion along a toolpath". **Look closer**, especially dependent claims and any family members. The dev.to author also flagged this one. |
| US 10,775,770 (https://patents.google.com/patent/US10775770B2/en) | Autodesk | Active, about 2038-08-28, priority 2017-06-22 | Support path offset from the overhang perimeter by a fraction of a bead width; single-bead-width walls; gap kept below the max bridge distance; breaks in continuous walls. | (a) Closest to "thin walls spaced by a bridge distance". Claim 1 text not read (**unverified**). **Look closer.** |
| US 9,688,024 (https://patents.google.com/patent/US9688024B2/en) | Adobe | Active, about 2035-12-02, priority 2013-08-30 | Tree supports with thin contact points. | Low: trees, not fins. |
| US 8,983,643 (https://patents.google.com/patent/US8983643) | Stratasys | Active, about 2033-08-14 | Support boundary polygon from hull and offsets, safety zone gap. | Low; claims 11+ unread. |
| US 11,059,103; US 11,555,277; Desktop Metal-style family (US 10,549,478, 10,357,828, 10,744,713, 11,148,360) | various (assignees **not confirmed**) | **Unverified** | Powder-bed metal: toothed breakaway interface, perforated walls. | Probably out of scope (metal, powder bed). Teeth contact may still deserve a look. |

Where each of your elements stands (our reading only):
- (a) Thin fins spaced by a bridging distance: Autodesk US 10,775,770 is nearest. Our twist (wave rings seeded at fin tops, spacing about 2 x reach) is not in anything I read.
- (b) Perforated or dotted contact: old (Stratasys) plus 3D Systems US 9,469,057 for the point version. Free-air extrusion stop/start along a fin top is a different mechanism but check dependent claims.
- (c) T/cross-section stiffened fins: no hit found in this pass. Stiffened ribs are general engineering practice. A direct search (for example "support rib T-section additive") was not run. **Unverified.**

Recommendation (our opinion): before public release, have a patent attorney run a freedom-to-operate check on US 9,469,057, US 10,775,770 and the Desktop Metal family. Publishing the design as dated prior art (like the dev.to disclosure did) lowers the risk of others patenting it. AGPL does not grant or remove patent rights. Log the outcome in `docs/security/register.md` (not opened here).

## 5. Guidance for our design

All values are starting points. **Our estimates unless a source is named**; none is test-printed yet.

| Parameter | Value | Basis |
|---|---|---|
| Fin thickness | 1 to 3 lines (0.4 to 1.2 mm at 0.4 mm nozzle); default 2 lines, 0.8 mm | Sources use 0.5 to 2.4 mm (masukomi, dev.to, RepRap). Under 1 line is not printable per Prusa (https://help.prusa3d.com/en/article/modeling-with-3d-printing-in-mind_164135/). |
| Fin spacing | `s = 2 x reach - margin` (margin about 20 %) | Wave reach from `overhangs-wave-arc.md` (our research). dev.to uses 30 mm for a flat face. Autodesk text says gap below max bridge distance. |
| Bridge limit check | wave reach is limited by rings per side; verify with the test print in `docs/test-prints/` | Needs a print. |
| Contact gap (Z) | 0 (owner's idea); fall back to 0.1 to 0.2 mm if the first layer will not bridge | Gusset stops 0.2 mm short (support-fins wiki); dev.to 0.1 to 0.15 mm; masukomi 1 mm offset with sprues. A zero gap risks fusing. |
| Perforation | Extrusion off for 1 to 2 mm every 3 to 6 mm along the contact | Tine spacing 6 mm and 2 mm (support-fins wiki). Tine tips 0.3 to 0.4 mm (masukomi). |
| Base | Fin foot 2 to 4 mm wide each side plus brim; chamfered contact, not a sharp edge | Slant 3D recap (snippet), dev.to crossbar 2 mm x 4 mm. |
| Standing on the part | Dotted contact line, 0.2 to 0.4 mm wide tips | As above. |

Slenderness and stiffness (own beam calculation, **unverified by test**):
- The load is small (nozzle drag and pressure on the overhang, roughly 0.1 to 1 N; **guess**), so the fin fails by lateral deflection, not Euler buckling. A cantilever fin of width W, thickness t, height H and lateral tip load F deflects `d = 4 F H^3 / (E W t^3)` (from `d = F H^3 / (3 E I)`, `I = W t^3 / 12`).
- Example: W = 20 mm, t = 0.8 mm, F = 0.5 N, E = 2 000 MPa (assumed for FDM PLA along the layer; across layers it is lower): d is about 0.33 mm at H = 15 mm and about 2.6 mm at H = 30 mm. So a free fin of about H/t of 20 or less (about 16 mm here) is plausible and taller fins need stiffeners.
- The effect scales with H^3 / t^3: doubling t cuts d by 8, doubling H raises it by 8.
- Stiffeners: a T foot or a cross wall at a spacing of about H/2 turns the fin into a plate supported on more sides (University of Zurich FDM guideline calls this a "supported wall": https://www.amf.uzh.ch/dam/jcr:fd1ee024-1a98-488b-89ec-ffd85befa786/Design-Guideline-FDM.pdf, snippet only). A "+" section raises I about the weak axis. Choose spacing by test.
- Fins on a non-planar field: layers tilt with the field, so interlayer strength is the weak direction under lateral load. Treat E as about half (**guess**).

## Open questions
1. What exactly does the Slant 3D video recommend (thickness, gap, tine size)? Needs a transcript or manual watch.
2. Is a zero Z gap reliable on PLA at 0.2 mm layers? Needs a test print.
3. Do US 9,469,057 and US 10,775,770 claim sets reach our design? Attorney review.
4. Search not done: Espacenet, Materialise, EOS, HP, Markforged; support-slimming papers; T-section support ribs.
5. Does the wave reach in `overhangs-wave-arc.md` assume an anchored edge on both sides of a span? Confirm before setting `s`.
