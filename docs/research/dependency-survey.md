# Dependency survey (S1 project setup)

Date: 2026-12-05. Target: CPython 3.13, Windows x64 (cross-platform later), `uv` hash-pinned lockfile, PyInstaller onedir. Project license AGPL-3.0-or-later.

## Method and sources

- PyPI JSON API (`https://pypi.org/pypi/<name>/json`): versions, upload dates, wheel tags, licenses, dependencies.
- PyPI integrity API (`https://pypi.org/integrity/<name>/<ver>/<file>/provenance`): PEP 740 attestations (wheel built and published from a named GitHub repo via trusted publishing).
- OSV (`https://api.osv.dev/v1/query`, `/v1/vulns/<id>`): known vulnerabilities for the latest version and for all history.
- GitHub REST API (`https://api.github.com/repos/<org>/<repo>` and git trees): activity and PyInstaller hook locations (PyInstaller core, `pyinstaller-hooks-contrib`, and each project's own repo).
- Anything marked **(unverified)** was not confirmed from a primary source. Nothing was downloaded or executed; reads only.
- "Rel/yr" is releases in the 12 months to 2026-12-05 (approximate, includes pre-releases). "cp313 win" means the latest version has an installable cp313 win_amd64 wheel (cp313, abi3, or pure-Python).

## Package table

| Package | Latest (date) | License (SPDX) | cp313 win wheel | Attested (trusted publishing) | OSV, latest version | Maintainers / activity |
|---|---|---|---|---|---|---|
| PySide6-Essentials | 6.12.1 (2026-12-01) | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | Yes (cp310-abi3) | No | None | Qt Company; 8 rel/yr |
| PySide6 (meta) | 6.12.1 | same | Yes (abi3) | n/a | None | Pulls Essentials + Addons + WebEngine + Pdf |
| pygfx | 0.18.0 (2026-11-17) | MIT (unverified; PyPI field blank) | Yes (any) | Yes, pygfx/pygfx | None | pygfx org; 881 stars; pushed 2026-11-30; ~3 rel/yr; 0.x |
| rendercanvas | 3.1.0 (2026-12-04) | MIT (unverified; PyPI field blank) | Yes (any) | Yes, pygfx/rendercanvas | None | pygfx org; 13 rel/yr; 3.0.0 only on 2026-11-05 |
| wgpu (wgpu-py) | 0.33.0 (2026-11-06) | BSD-2-Clause | Yes (py3-none-win_amd64, bundles wgpu-native) | Yes, pygfx/wgpu-py | None | pygfx org; 710 stars; 7 rel/yr; 0.x |
| numpy | 2.5.5 (2026-11-15) | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | Yes cp313 | Yes, numpy/numpy-release | None | NumFOCUS; monthly |
| scipy | 1.18.1 (2026-08-21) | BSD-3-Clause (+ bundled components) | Yes cp313 | Yes, scipy/scipy-release | None | NumFOCUS; ~quarterly |
| trimesh | 5.2.2 (2026-11-22) | MIT | Yes (any) | Yes, mikedh/trimesh | None | One lead maintainer (user-owned repo); 18 rel/yr; 3.7k stars |
| manifold3d | 3.5.5 (2026-11-13) | Apache-2.0 | Yes cp313 | Yes, elalish/manifold | None | One lead (user-owned repo); pushed 2026-12-05 |
| cadquery-ocp | 8.0.1.1.0 (2026-10-05) | Apache-2.0 (bundles OCCT, LGPL-2.1 + exception) | Yes cp313 | No | None | CadQuery org; 5 rel/yr; hard-pins `vtk==9.6.2` |
| cadquery-ocp-novtk | 8.0.1.1.0 (2026-10-05) | Apache-2.0 (+ OCCT) | Yes cp313 (47.8 MB) | No | None | Same org and cadence |
| build123d (optional) | 0.14.0 (2026-12-04) | Apache-2.0 | Yes (any) | Yes, gumyr/build123d | None | One lead (user-owned repo); 0.x; large dep list |
| shapely | 2.2.0 (2026-10-07) | BSD-3-Clause | Yes cp313 | Yes, shapely/shapely | None | shapely org; 2 stable rel/yr; bundles GEOS |
| msgspec | 0.23.0 (2026-11-28) | BSD-3-Clause | Yes cp313 | Yes, msgspec/msgspec | None | msgspec org; 0.x; zero deps |
| pydantic | 2.14.4 (2026-11-19) | MIT | Yes (any) | Yes, pydantic/pydantic | None | Company-backed; 20 rel/yr; needs pydantic-core (Rust) |
| pytest | 9.2.0 (2026-10-27) | MIT | Yes (any) | Yes, pytest-dev/pytest | None | Large team |
| hypothesis | 6.170.28 (2026-12-04) | MPL-2.0 | Yes | No | None | Small core team; ~146 rel/yr |
| pytest-qt | 4.5.0 (2025-07-01) | MIT | Yes (any) | Yes, pytest-dev/pytest-qt | None | pytest-dev; **no release in 17 months**; repo pushed 2026-11-30 |
| pytest-benchmark | 5.3.1 (2026-11-01) | BSD-2-Clause | Yes (any) | No | None | Single maintainer; 2 rel/yr |
| syrupy | 7.0.3 (2026-11-21) | MIT | Yes (any) | Yes, syrupy-project | None | Org; major 7.0 on 2026-11-11, 4 releases since |
| ruff | 0.17.6 (2026-11-19) | MIT | Yes (win_amd64) | No | None | Astral; weekly |
| pyright (PyPI wrapper) | 1.1.414 (2026-09-10) | MIT | Yes (any) | No | None | Community wrapper (one individual); downloads Node + npm package at first run |
| pip-audit | 2.10.1 (2026-06-10) | Apache-2.0 | Yes (any) | Yes, pypa/pip-audit | None | PyPA / Trail of Bits; ~2 rel/yr |
| pip-licenses | 6.0.1 (2026-12-03) | MIT | Yes (any) | Yes, raimon49/pip-licenses | None | Single maintainer; 6.0.0 final only 2026-12-02 |
| PyInstaller | 6.22.3 (2026-09-12) | GPL-2.0-or-later with bootloader exception | Yes (win_amd64) | No | None | Org; ~monthly; 13k stars |
| pyinstaller-hooks-contrib | 2026.10 (2026-11-10) | mixed GPL-2.0/Apache-2.0 (unverified) | Yes (any) | No | None | Org; monthly |
| maturin (later) | 1.16.0 (2026-10-29) | MIT OR Apache-2.0 | Yes (win_amd64) | Yes, PyO3/maturin | None | PyO3 org |

Attestation "No" means the provenance endpoint returned 404 for the latest file; the package may still use a normal token-based upload.

## Vulnerability history (OSV)

No advisory affects the latest version of any candidate. Historic advisories, all fixed far below the pinned versions:

- pytest GHSA-6w46-j5rx-g56g (tmpdir handling, published 2026-01-22): fixed in 9.0.3.
- PyInstaller GHSA-p2xp-xx3r-mffc (local privilege escalation, 2025-09-10): fixed in 6.0.0. Older LPEs fixed in 3.6 and 5.13.1.
- numpy: several old advisories (deserialization, buffer, file write), all fixed. Keep `np.load(allow_pickle=True)` banned.
- scipy GHSA-xp76-357g-9wqq (fixed 0.12.1); pydantic ReDoS and infinity-date advisories (fixed by 2.4.0).
- No OSV records at all for the rest. Absence is not proof of safety: bundled native libraries (Qt, OCCT, GEOS, wgpu-native) are only covered if their advisories get mapped to the PyPI package, so check them separately per release.

## Notes per package

**PySide6 vs Essentials.** The meta-package adds Addons, WebEngine (Chromium: large attack surface, rapid patch cadence) and Pdf. We need Core/Gui/Widgets (plus OpenGL if needed), all in Essentials. PyInstaller core ships per-module PySide6 hooks (`PyInstaller/hooks/hook-PySide6.*.py`, verified in the repo tree) that collect plugins and translations. Avoid `--collect-all PySide6`. LGPL relinking is satisfied by onedir; AGPL project makes it moot.

**pygfx / rendercanvas / wgpu.** All three ship in-tree PyInstaller hooks with freeze tests (`pygfx/__pyinstaller/hook-pygfx.py`, `rendercanvas/__pyinstaller/hook-rendercanvas.py`, `wgpu/__pyinstaller/hook-wgpu.py`, verified in repo trees). wgpu's Windows wheel bundles wgpu-native; its hook collects it. Best freezing story of the stack. Risks: all 0.x or freshly bumped. pygfx 0.18 requires `rendercanvas>=2.7.0` with no upper bound while rendercanvas 3.0.0 is only a month old, so smoke-test the combination (unverified). pygfx also pulls freetype-py, uharfbuzz, jinja2, hsluv, pylinalg (extra native wheels; hooks-contrib has `hook-freetype.py`). That the rendercanvas Qt backend works with Essentials only is unverified; test in S1.

**numpy / scipy.** Mature, attested, frequent. PyInstaller numpy/scipy hook coverage was not confirmed here (unverified); both are routinely frozen. scipy is large; import only needed submodules.

**trimesh.** Pure Python, numpy-only core. Install without `[all]` to keep imports and untrusted-loader surface small. `hook-trimesh.py` exists in hooks-contrib. Bus-factor risk; we use a narrow slice (STL/3MF/OBJ I/O), so replacement is feasible.

**manifold3d.** Native cp313 wheel, attested. No hook found in PyInstaller or hooks-contrib; single extension module with no data files, so a default freeze should work (unverified, covered by the S1 freeze smoke test).

**cadquery-ocp vs novtk.** `cadquery-ocp` hard-pins `vtk==9.6.2`, a second graphics stack with many extra DLLs (hooks-contrib has ~150 vtkmodules hooks, which shows the freeze burden). We render with pygfx. `cadquery-ocp-novtk` is the same OCCT binding without VTK, and is what build123d depends on. Both need `cadquery-ocp-proxy` (tiny pure-Python version-tracking package, same maintainer). Neither is attested, so the lockfile hash is the only integrity control. No hook exists in hooks-contrib or the OCP repo (verified by tree search); with many DLLs expect `collect_dynamic_libs("OCP")` / `collect_submodules` work (unverified). Python <3.15 required.

**build123d (optional).** Large transitive tree (ipython, scipy, ezdxf, fonttools, svgpathtools, anytree, ocpsvg, ocp_gordon, trianglesolver), 0.x API, released yesterday. Keep out of S1.

**shapely.** Stable, bundles GEOS, `hook-shapely.py` in hooks-contrib. Justify against trimesh slicing and manifold3d CrossSection before adopting.

**msgspec vs pydantic.** msgspec has zero dependencies, a single extension module, strict typed decoding, no import-time codegen (no hook; freeze unverified). pydantic adds `pydantic-core` (Rust), `typing-inspection`, `annotated-types`, and has a longer advisory history (ReDoS); `hook-pydantic.py` exists.

**Dev tools.** pytest-qt is stale but its repo is active; verify PySide6 6.12 compatibility in S1. pytest-benchmark is single-maintainer and unattested (dev-only). **The PyPI `pyright` package is a community wrapper that downloads Node.js and the npm `pyright` package at first run**, outside lockfile hashes. PyInstaller is GPL-2.0-or-later with a bootloader exception that allows any license for frozen output. maturin only if native code is approved.

## 1. Recommended pin list (S1)

Policy: no release younger than 14 days and no pre-releases (set `exclude-newer = "2026-11-21T00:00:00Z"` under `[tool.uv]`). Where the latest is younger, the prior release is pinned. Every version below has cp313 win_amd64 or pure-Python artifacts on PyPI.

Runtime:

```
PySide6-Essentials==6.12.0      # 6.12.1 (2026-12-01) once it has soaked, after 2026-12-15
PySide6-Addons==6.12.0          # QtWebView only (ADR-0029); same version as Essentials, always
pygfx==0.18.0
rendercanvas==3.0.1             # 3.1.0 is 1 day old; smoke-test with pygfx 0.18, fall back to 2.7.2
wgpu==0.33.0
numpy==2.5.5
scipy==1.18.1
trimesh==5.2.1                  # 5.2.2 is 13 days old
manifold3d==3.5.5
cadquery-ocp-novtk==8.0.1.1.0   # plus cadquery-ocp-proxy==8.0.1.1.0 (transitive)
shapely==2.2.0                  # only if the 2D contour design needs it
msgspec==0.22.0                 # 0.23.0 is 7 days old
```

Dev:

```
pytest==9.2.0
hypothesis==6.170.17
pytest-qt==4.5.0
pytest-benchmark==5.3.1
syrupy==7.0.2                   # 7.0.3 landed 16 h after the quarantine cutoff (S1 setup)
ruff==0.17.6
mypy==2.4.1                    # type checker (replaces basedpyright; see 2026-12-05 mypy section)
mypy-extensions==1.2.0          # transitive of mypy and librt
pathspec==1.1.1                 # transitive of mypy
ast-serialize==0.13.1           # transitive of mypy; Rust parser extension (mypyc org)
librt==0.17.0                   # transitive of mypy; mypyc runtime library (mypyc org)
cadquery-ocp-stubs==8.0.1.1.0   # type stubs for cadquery-ocp-novtk; same CadQuery build system
pytest-cov==7.1.0               # coverage plugin
coverage==7.17.4                # transitive of pytest-cov; 7.17.5/7.18.0 are past the cutoff
pip-audit==2.10.1
pip-licenses==5.5.5             # 6.x is days old and a new major
pyinstaller==6.22.3
pyinstaller-hooks-contrib==2026.10
```

Not in S1: build123d, PySide6 meta-package, cadquery-ocp (VTK), pydantic, maturin.

### PySide6-Addons 6.12.0 (vetted 2026-12-29 for the Printers tab)

Verdict of the `security-auditor`: accepted with conditions, all met in [ADR-0029](../adr/0029-printer-page-in-the-app.md).

| Check | Result |
|---|---|
| Need | `QtWebView` (Microsoft Edge WebView2 in a Qt window) is only in Addons |
| Identity | Qt for Python team, same project and release as Essentials, which it requires in exactly this version |
| Integrity | No attestation on PyPI. The Windows wheel's SHA-256 (`98d8d620…78b02b0`) matches PyPI and `uv.lock` |
| Vulnerabilities | None known for 6.12.0 (PyPI, OSV, `pip-audit`). Qt's own advisories aren't mapped to the package: check them before each release |
| License | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only |
| Age | Uploaded 2026-10-08, before the quarantine cutoff |
| Contents | No Chromium. Also Qt Multimedia with FFmpeg, 3D, Charts and more, which we don't import. **The installer gets only `QtWebView.pyd`, `Qt6WebView.dll` and `qtwebview_webview2.dll`**; `packaging/anticline.spec` stops the build otherwise |
| Exit plan | Everything is behind `ui.web_view`; the fallback is the user's browser |

## 2. Decisions on "vs" pairs

- **PySide6-Essentials over PySide6:** same Qt core, drops WebEngine/Chromium and Addons; smaller native attack surface and update churn. Since 2026-12-29 Addons is installed too, for one module (end of §1).
- **cadquery-ocp-novtk over cadquery-ocp:** we render in pygfx, so avoid the pinned `vtk==9.6.2` stack and its DLL freeze burden.
- **msgspec over pydantic:** zero dependencies and strict typed decoding suffice for versioned project files; revisit only if complex validation UX is needed.
- **build123d:** defer; optional extra only if a CAD-scripting feature is approved.

## 3. Reusable dependency vetting checklist

1. **Need:** can the stdlib or an existing dependency do it? Record new runtime dependencies in an ADR.
2. **Identity:** exact PyPI name matches the official repo's documented install name; compare project URL, org, and downloads (typosquat check).
3. **Wheels:** cp313 win_amd64 (or pure) wheel exists for the exact version; check manylinux and macOS wheels for the cross-platform plan. No sdist-only builds (they run arbitrary build code).
4. **Provenance:** check PEP 740 attestation at `https://pypi.org/integrity/<pkg>/<ver>/<file>/provenance`; note when absent.
5. **Maintenance:** last release, cadence, maintainer count, org vs individual, archived status. State a fallback for single-maintainer packages.
6. **Vulnerabilities:** OSV query for the exact version and history; check bundled native libraries (Qt, OCCT, GEOS, wgpu-native) separately; run `pip-audit` in CI.
7. **License:** SPDX recorded and AGPL-compatible; add to the provenance log; check bundled components with `pip-licenses`.
8. **Transitives:** list `requires_dist`; challenge any new heavy or native transitive; use no more extras than needed.
9. **Age:** no release under 14 days old, no pre-releases (`exclude-newer`).
10. **Install and runtime behavior:** no network downloads at install, import, or first run (document exceptions such as the pyright wrapper); lockfile hashes mandatory.
11. **Freezing:** built-in or contrib hook exists, or add a CI smoke test that launches the frozen exe and imports the package; record the required collect flags.
12. **Untrusted input:** parsers run in the worker process (PLAN §6.4); ban pickle and similar unsafe features.
13. **Exit plan:** one line on how to replace it if abandoned.

## 4. Red flags and blockers

No hard blockers to adopting the S1 pin list. Items to resolve in S1:

1. **OCP has no PyInstaller hook (gating for CAD import).** Add a freeze smoke test that imports `OCP` and reads a STEP file from the test models; unattested wheels leave the lockfile hash as the only integrity control.
2. **rendercanvas 3.x is new and pygfx 0.18 has no upper bound;** verify the pair, fall back to rendercanvas 2.7.2. The pygfx stack is 0.x: pin exactly and keep the viewer behind an interface.
3. **pyright wrapper downloads Node/npm at runtime,** bypassing hash pinning. Dev-only; pin version and force the npm version in CI, or run npm pyright with its own lockfile.
4. **Single-maintainer packages:** trimesh, manifold3d, build123d, pytest-benchmark, pip-licenses. Acceptable for narrow use; note fallbacks.
5. **pytest-qt stale** (no release in 17 months); confirm PySide6 6.12 support or write minimal `QTest` fixtures.
6. **Unverified:** pygfx/rendercanvas license text (believed MIT), hooks-contrib license mix, numpy/scipy hook coverage, manifold3d and msgspec freeze behavior, rendercanvas Qt backend under Essentials only, bundled Qt/OCCT/GEOS advisories.
7. **Typosquat-prone names:** `cadquery-ocp`, `cadquery-ocp-novtk`, `cadquery-ocp-proxy` vs separate `OCP` and `cadquery`; `wgpu` (correct) vs `wgpu-py`; `pyright` (wrapper) vs the npm package. Pin names exactly as listed.

## S1 setup verification (2026-12-05)

- `uv lock` with `exclude-newer = 2026-11-21T00:00:00Z` resolved 71 packages. One pin violated the quarantine: **syrupy 7.0.3** was published 2026-11-21 16:07 UTC, after the cutoff, so it falls back to **7.0.2** as this survey suggested.
- Every runtime package imports on Python 3.13.11.
- `pip-audit`: **no known vulnerabilities** in the installed set.
- Licenses marked unverified above are now confirmed from the bundled license files: **pygfx BSD-2-Clause, rendercanvas BSD-2-Clause, pylinalg MIT**.
- The viewport autotest was re-run on the pinned set (rendercanvas 3.0.1, PySide6-Essentials 6.12.0, RTX 3070, screen present). Orbit median 9.1 ms (p95 13.6), scrub median 8.5 ms (p95 12.5), 95 KB of uniform uploads per scrub sweep. Equivalent to the spike's results on rendercanvas 3.1.0.

## Dev tooling additions (2026-12-05)

Vetted against section 3. Sources: PyPI JSON (`https://pypi.org/pypi/<pkg>/<ver>/json`), PEP 740 endpoint (`https://pypi.org/integrity/<pkg>/<ver>/<file>/provenance`), OSV (`https://api.osv.dev/v1/query`), GitHub API, `https://nodejs.org/dist/index.json`. Quarantine cutoff 2026-11-21T00:00Z; all five are older.

| Package | Version (uploaded UTC) | Win cp313 wheel | PEP 740 | License | OSV (exact + history) | Transitives | Verdict |
|---|---|---|---|---|---|---|---|
| basedpyright | 1.40.2 (2026-10-04) | Yes, py3-none-any (13.7 MB, bundles pyright JS) | No (404) | MIT | None / none | nodejs-wheel-binaries | ADOPT WITH CONDITIONS |
| nodejs-wheel-binaries | 24.19.0 (2026-08-19) | Yes, py2.py3-none-win_amd64 (42.4 MB) | Yes, njzjz/nodejs-wheel `build_wheel.yml` | MIT (Node: MIT plus bundled permissive third-party) | None / none | none on 3.13 | ADOPT WITH CONDITIONS |
| cadquery-ocp-stubs | 8.0.1.1.0 (2026-10-05) | Yes, py3-none-win_amd64 (2.7 MB) | No (404) | Apache-2.0 | None / none | none | ADOPT |
| pytest-cov | 7.1.0 (2026-03-21) | Yes, py3-none-any | No (404) | MIT | None / none | coverage, pluggy, pytest | ADOPT |
| coverage | 7.17.4 (2026-11-20) | Yes, cp313-win_amd64 (232 KB) | Yes, coveragepy/coveragepy `publish.yml` (env `pypi`) | Apache-2.0 | None / none | none (tomllib is stdlib on 3.11+) | ADOPT |

Install-time network: none for all five. All ship wheels; the lock also lists sdists, but uv installs wheels. nodejs-wheel-binaries' sdist is an 8 KB stub that builds Node from source only if no wheel matches. Runtime network: none by design for coverage, pytest-cov, stubs.

**nodejs-wheel-binaries (most scrutiny).**
- Publisher: unofficial. Not from the Node.js project. Maintainer Jinzhe Zeng (`njzjz`), repo `njzjz/nodejs-wheel`, MIT, 29 stars, renovate-bot driven, pushed 2026-12-01 (`https://github.com/njzjz/nodejs-wheel`). basedpyright's maintainer (DetachHead) has a commit there.
- Build: CMake downloads `https://github.com/nodejs/node/archive/refs/tags/v<ver>.tar.gz` and compiles it in GitHub Actions via cibuildwheel (`CMakeLists.txt`). I saw no `URL_HASH` check in the lines I read. So `node.exe` is **compiled by the wheel author's CI, not the official nodejs.org binary**; it will not be byte-identical to `node-v24.19.0-win-x64.zip` (official SHA-256 `57f71ab3...ff4c73`, `https://nodejs.org/dist/v24.19.0/SHASUMS256.txt`). Not byte-compared here. Whether source equals the upstream tag is only as trustworthy as GitHub's tag archive (unverified beyond that).
- Provenance: the win_amd64 wheel has a valid PEP 740 attestation tying it to `njzjz/nodejs-wheel` `build_wheel.yml` (trusted publishing). This proves where it was built, not that the build is reproducible. The lockfile hash pins the artifact.
- **Stale Node (finding, medium).** 24.19.0 was released 2026-08-03. Node 24.22.1 (2026-10-21, 9 CVEs: http, dns, tls, permission model, crypto, brotli) and 24.22.3 (2026-11-11, security release: 7 High in http2/tls, 6 Medium, 3 Low) are newer; latest is 24.23.0 (2026-11-30) (`https://nodejs.org/dist/index.json`; changelog `https://github.com/nodejs/node/blob/main/doc/changelogs/CHANGELOG_V24.md`). The only newer PyPI releases are `rc` pre-releases (e.g. 26.12.0rc0), so no fixed stable wheel exists. Node 24.19.0 is itself the newest stable wheel (and 24.17.0 was uploaded the same day).
- Exposure is low: Node only runs the type checker on our own source, with no listening sockets, no http/http2/tls server and no untrusted network input. Most of these CVEs are in server-side or network components we do not use. The permission-model and zlib/brotli items are also not reachable.
- Conditions: (1) never run Node/basedpyright on untrusted code or as a server; (2) re-check PyPI for a newer stable 24.x wheel at each dependency refresh (bump after the 14-day soak); (3) keep it dev-only and out of the PyInstaller bundle; (4) CI pre-commit must use the locked env, never `npx` or downloaded Node.
- Exit plan: install Node LTS from nodejs.org (verify SHA-256) and run `basedpyright` against it, or use pyright npm with its own lockfile.

**basedpyright.** Fork of Microsoft pyright by DetachHead (`https://github.com/detachhead/basedpyright`), MIT; the PyPI name matches the repo's documented install name. 120 releases, steady cadence (1.40.0 on 2026-09-07, 1.40.2 on 2026-10-04). Not attested. Single lead maintainer, so the condition is to pin exactly and keep config in `[tool.basedpyright]` so plain pyright remains a drop-in fallback. Fixes the earlier flagged `pyright` wrapper problem: Node is a hashed wheel dependency rather than a first-run download, so red flag 3 above (runtime download bypassing hashes) is resolved for the type checker. Whether basedpyright performs any update check or telemetry is **unverified** (docs page not retrievable); run it offline once in CI to confirm.

**cadquery-ocp-stubs (identity claim verified).**
- PyPI metadata is thin: author "Bernhard Walter", no project URLs, no `requires_dist`. This is the same author string as `cadquery-ocp` and `cadquery-ocp-novtk` on PyPI.
- The CadQuery org repo `CadQuery/ocp-build-system` documents it: "`cadquery_ocp_stubs-8.0.1.1.0`, API stubs for OCP 8.0.1.1 are created by the above github workflow", and ships a `pypi-stubs/` directory (`https://github.com/CadQuery/ocp-build-system`). Its README also names `cadquery_ocp-8.0.1.1.0` and `cadquery_ocp_novtk-8.0.1.1.0`. Top contributors: bernhard-42 (608 commits), jmwright (226), jdegenstein (30). The stubs are generated in `CadQuery/OCP` CI (`.github/workflows/build-job.yml`, "Generate stubs" step).
- Caveat: the older `CadQuery/OCP-stubs` repo is dead (last push 2023-02-04, adam-urbanczyk); current stubs come from `ocp-build-system`. The `release.yml` publishes with a `PYPI_API_TOKEN` secret (not trusted publishing), consistent with no attestations on the whole family.
- I could not read the PyPI maintainer list (project page HTML is not retrievable by tooling); the PyPI owner list is **unverified**. Identity rests on author field, repository docs, matching version numbers, and the build system. The version tracks the binding exactly (8.0.1.1.0), and the earlier history is consistent (7 releases since 2025-01).
- Stubs are type-only files; nothing imports at runtime.
- Note: `cadquery-ocp-stubs` is a stubs-only package for `cadquery-ocp`; stubs for the `novtk` variant should be the same OCP API, but VTK-dependent signatures may mention VTK types (unverified). Keep pyright `reportMissingModuleSource` settings in mind.

**pytest-cov.** Maintained under pytest-dev (`https://github.com/pytest-dev/pytest-cov`); author Marc Schlaich, maintainer Ionel Cristian Maries. Pure Python, MIT, no attestation. 7.0.0 (2025-09), 7.1.0 (2026-03). Needs `coverage>=7.10.6`, satisfied. Exit plan: run `coverage run -m pytest` directly.

**coverage.** Ned Batchelder, `coveragepy/coveragepy` (`https://github.com/coveragepy/coveragepy`), Apache-2.0 (compatible with AGPL-3.0-or-later), attested, cp313 win_amd64 C tracer. Newer 7.17.5 (2026-11-23) and 7.18.0 (2026-11-29) are inside the quarantine window; 7.17.4 is correct. Coverage can run user `sitecustomize`-style plugins (`[tool.coverage] plugins`, `.coveragerc`); keep config in `pyproject.toml` only.

**Verdicts.**
- basedpyright 1.40.2: ADOPT WITH CONDITIONS (exact pin; verify offline behaviour in CI; pyright fallback).
- nodejs-wheel-binaries 24.19.0: ADOPT WITH CONDITIONS (dev-only, never on untrusted code, known-stale Node with unpatched 24.22.x security fixes, re-check for newer stable wheel each refresh; unofficial source-built binary, attested but not the official build).
- cadquery-ocp-stubs 8.0.1.1.0: ADOPT (identity confirmed via CadQuery/ocp-build-system; PyPI owner list unverified).
- pytest-cov 7.1.0: ADOPT.
- coverage 7.17.4: ADOPT.

**Red flags.** (1) Node 24.19.0 lags 24.23.0 by two security releases, with no fixed stable wheel on PyPI. (2) Node binary is third-party compiled, not nodejs.org's. (3) No attestations for basedpyright, stubs or pytest-cov; the lockfile hash is the only integrity control.

**Follow-up: basedpyright runtime network behaviour (static check of tag v1.40.2).**
- Python wrapper: `basedpyright/run_node.py` only calls `nodejs_wheel.executable.node([<script>.js, ...args])`; `basedpyright/pyright.py` and `basedpyright/__init__.py` contain no HTTP, socket, subprocess or download code. Entry points `packages/pyright/index.js` and `packages/pyright/langserver.index.js` are tiny launchers (`https://github.com/DetachHead/basedpyright/tree/v1.40.2/basedpyright`).
- Searches of the tag's file tree found no telemetry or analytics file, and no `update`/`telemetry`/`fetch`/`npm` references in `packages/pyright/src/pyright.ts`, `packages/pyright-internal/src/pyright.ts` or `packages/pyright-internal/src/common/fullAccessHost.ts`. The only hits were URLs in comments. `packages/pyright-internal/package.json` lists no telemetry, fetch or update-notifier library.
- Expected local behaviour: `fullAccessHost.ts` spawns the project's Python to read search paths (local process, no network).
- Result: no update check or telemetry found. This is a static grep, not a packet capture, so the risk is low rather than zero; the offline CI run remains a cheap confirmation. The earlier "unverified" flag is therefore resolved as "none found".
- Completeness: all five packages were covered for every checklist item. Still unverified: PyPI owner lists (project pages are not machine-readable here) and a byte comparison of the wheel's `node.exe` with nodejs.org builds (expected to differ).


## Type checker switch: mypy (2026-12-05)

The owner dropped basedpyright. mypy needs no Node runtime, so SEC-001 and SEC-002 (stale Node, third-party Node build) no longer apply. Sources: PyPI JSON (`https://pypi.org/pypi/<pkg>/<ver>/json`), PEP 740 endpoint (`https://pypi.org/integrity/<pkg>/<ver>/<file>/provenance`), OSV (`https://api.osv.dev/v1/query`), GitHub API and raw files. Quarantine cutoff `exclude-newer = 2026-11-21T00:00Z`; all five are older. Nothing was downloaded or executed.

| Package | Version (uploaded UTC) | Win cp313 wheel | PEP 740 | License | OSV (exact + history) | Transitives | Verdict |
|---|---|---|---|---|---|---|---|
| mypy | 2.4.1 (2026-10-28) | Yes, cp313-win_amd64 (11.4 MB, mypyc-compiled); also py3-none-any | No (404 for wheel and sdist) | MIT | None / none | typing_extensions, mypy_extensions, pathspec, librt, ast-serialize | ADOPT WITH CONDITIONS |
| ast-serialize | 0.13.1 (2026-10-17) | Yes, cp39-abi3-win_amd64 (1.2 MB, Rust) | Yes, `mypyc/ast_serialize` `build_wheels.yml` (wheel and sdist) | MIT (vendored Ruff crates also MIT) | None / none | none | ADOPT WITH CONDITIONS |
| librt | 0.17.0 (2026-11-19) | Yes, cp313-win_amd64 (139 KB, C) | Yes, `mypyc/librt` `buildwheels.yml` | MIT | None / none | mypy_extensions>=1.2.0 | ADOPT |
| mypy-extensions | 1.2.0 (2026-11-03) | Yes, py3-none-any | No (404) | MIT | None / none | none | ADOPT |
| pathspec | 1.1.1 (2026-04-27) | Yes, py3-none-any | Yes, `cpburnz/python-pathspec` `publish-to-pypi.yml` (env `pypi`) | MPL-2.0 (PyPI classifier and repo LICENSE; no SPDX field) | None / none | none (extras only) | ADOPT |

**Identity: no typosquat found.**
- `mypy 2.4.1` `requires_dist` (PyPI JSON) names exactly `librt>=0.16.0; platform_python_implementation != "PyPy"`, `ast-serialize<1.0.0,>=0.12.1`, `mypy_extensions>=1.0.0`, `pathspec>=1.0.0` and `typing_extensions>=4.6.0` (for python < 3.15). mypy's own `pyproject.toml` at tag v2.4.1 lists the same (`https://github.com/python/mypy/blob/v2.4.1/pyproject.toml`). `mypy/nativeparse.py` at v2.4.1 does `import ast_serialize` and `from librt.internal import ...`, so both are real runtime imports, not decoys.
- `ast-serialize`: PyPI author Jukka Lehtosalo (mypy's lead, 5,438 commits on python/mypy), Homepage `https://github.com/mypyc/ast_serialize`. The `mypyc` GitHub org is the mypy compiler project's org and also hosts `librt`. Contributors of the repo: JukkaL (194), ilevkivskyi (70; mypy core). Created 2026-02-02, 23 releases since 2026-01-28 (young, fast-moving). Version in the lockfile is the highest the `<1.0.0` spec allows at the cutoff.
- `librt`: authors Jukka Lehtosalo and Ivan Levkivskyi, repo `https://github.com/mypyc/librt` (JukkaL, ilevkivskyi top contributors), created 2025-09-14, 34 releases. Its README describes it as "mypyc runtime library".
- `mypy-extensions`: `python/mypy_extensions` (python org, "The mypy developers"), 157 stars, long-standing. `pathspec`: Caleb P. Burns, `cpburnz/python-pathspec`, 239 stars, attested publish from that repo.
- Not verified: the PyPI owner/maintainer lists (project pages are not machine-readable here). Identity rests on author fields, repo contributors, the mypy-side import and requirement, and attestations tying the two unfamiliar wheels to the `mypyc` repos.

**Native code shipped (Windows).**
- mypy: mypyc-compiled C extensions (`.pyd`) built from its own Python source; a pure-Python wheel also exists, uv picks the cp313 wheel.
- ast-serialize: one Rust cdylib (PyO3, built with maturin-action) containing a vendored copy of Astral's Ruff parser crates (Ruff 0.16.3 values; `crates/` in the repo) used to parse Python and emit mypy's binary AST format. `Cargo.lock` (181 crates) has no HTTP, TLS or async-runtime crates (checked for reqwest, hyper, ureq, curl, openssl, tokio, mio, socket2, native-tls, rustls). The README says "This is work in progress" and that it will "eventually replace the current mypy parser", yet mypy 2.4.1 already requires it.
- librt: C extension (`lib-rt/`, mypyc runtime helpers: strings, bytes, base64, random, time, threading). No network code files in the tree listing.

**Checklist notes.**
- Wheels: all five have a cp313 win_amd64 or pure wheel; macOS, manylinux and musllinux wheels also exist for mypy, librt and ast-serialize, so the cross-platform plan holds. The lock lists sdists, but uv installs wheels. The ast-serialize sdist would need a Rust toolchain and the librt/mypy sdists a C compiler; do not install with `--no-binary`.
- Maintenance: mypy is active (pushed 2026-12-04, releases 2.4.0 on 2026-10-01 and 2.4.1 on 2026-10-28, 20.7k stars, PSF-adjacent `python` org, many maintainers). Fallback if abandoned: pyright (MIT; same `[tool.*]` config concept) or basedpyright again.
- OSV: no record for any of the five, exact version or history (all queries returned empty). Absence is not proof; Ruff-derived parser code inside ast-serialize is covered by no advisory feed, so only upstream release notes help.
- Install-time network: none (wheels only). Runtime: mypy does not phone home; it reads and writes `.mypy_cache` in the project directory. `--install-types` (needs `pip`) would download stub packages, so never use it.
- Age: uploads 2026-04-27 to 2026-11-19, all before the cutoff. librt 0.17.0 is two days older than the cutoff, but ages 16 days today, so it passes the 14-day rule. No pre-releases.
- Freezing: dev-only, kept out of the PyInstaller bundle (no hook needed).
- Untrusted input: mypy parses Python source only. It must never run on untrusted code with plugins enabled (mypy plugins and `[tool.mypy] plugins` execute arbitrary Python), and mypy config can name plugins, so keep config in `pyproject.toml` and review any change. Cache files are a binary format (`.mypy_cache`); do not restore a cache from an untrusted source (CI caches keyed by lockfile only).
- Exit plan: replace with pyright/basedpyright; drops all five packages at once.

**Verdicts.**
- mypy 2.4.1: ADOPT WITH CONDITIONS (dev-only; no plugins; `[tool.mypy]` in `pyproject.toml` only; never `--install-types`; no untrusted cache; unattested, lockfile hash is the only integrity control).
- ast-serialize 0.13.1: ADOPT WITH CONDITIONS (legitimate mypyc-org package, attested; young, work-in-progress Rust parser with vendored Ruff code; dev-only; exact pin; re-run `pip-audit` at each refresh).
- librt 0.17.0: ADOPT.
- mypy-extensions 1.2.0: ADOPT (unattested, python org, 5 KB pure Python).
- pathspec 1.1.1: ADOPT (MPL-2.0 is file-level copyleft and may be combined with AGPL-3.0-or-later via MPL section 3.3; dev-only and unmodified, so no obligation arises).

**Red flags.** None that block. Watch items: (1) ast-serialize is labelled work in progress and is only 8 months old with 23 releases, but is the same maintainers' package; (2) mypy itself has no attestations; (3) pathspec has no SPDX license field on PyPI, so `pip-licenses` may show it as MPL-2.0 by classifier only. Removal of basedpyright also drops `nodejs-wheel-binaries` and the `[tool.basedpyright]` table in `pyproject.toml` still needs migrating to `[tool.mypy]` (not done here; per instructions only the survey file was edited). SEC-001 and SEC-002 can be closed once the lockfile no longer contains those packages.
