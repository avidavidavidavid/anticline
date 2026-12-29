# Security policy

## Reporting a vulnerability

**Please don't open a public issue.** Report privately through GitHub: go to this repository's **Security** tab and choose **Report a vulnerability**. GitHub keeps the report visible only to you and the maintainer.

Include what you found, how to reproduce it (a sample file helps), the version or commit, and your OS.

**What happens next:**
- You get an acknowledgement within **7 days**.
- We agree on a fix and a disclosure date. The default is coordinated disclosure: the details go public when a fix is released, or after **90 days**, whichever comes first.
- You are credited in the release notes unless you'd rather not be.

## Supported versions

Anticline is in **beta**. Only the latest release and `main` get security fixes.

## Scope

In scope:
- **Untrusted input:** CAD and mesh import (STEP, IGES, BREP, STL, OBJ, 3MF), `.anticline` project files and preset JSON files. Anything that makes them run code, write outside the expected place, or escape the import worker process.
- **G-code generation:** the template engine, start and end G-code handling, and the export gate that refuses unsafe toolpaths.
- **The Windows build** (PyInstaller) and its worker mode.
- **Dependencies:** a vulnerable pinned dependency that is reachable from Anticline.

Out of scope:
- G-code you write yourself, such as custom start or end G-code in your own printer settings. It goes to the printer exactly as written, like any G-code file.
- Printer firmware and the printer's own network services.
- Denial of service by a file you chose to open yourself, unless it crashes or hangs the app beyond what the "stop slicing" control can end.

## How Anticline is built to be safe

- Imported CAD and mesh files are parsed in a **separate worker process** with a timeout, so a crash or hang can't take down the app.
- No `eval`, `exec`, `pickle` or `shell=True` anywhere. The G-code template engine evaluates a whitelisted expression subset.
- **Project and preset files are data.** They can never make anything run. Project files never carry start or end G-code.
- No network access without an explicit user action, with one exception: when it starts, the app asks GitHub at most once a day whether there is a newer version. It sends its name and version and nothing else (GitHub sees the IP address, as any website does), never downloads anything, and can be switched off in Preferences ([ADR-0028](docs/adr/0028-check-for-updates.md)). The Printers tab loads your printer's own web page when you open it, after you entered the address; the page can't reach the app or your files, but it can send requests on your network, as in any browser. The address stays in your preferences ([ADR-0029](docs/adr/0029-printer-page-in-the-app.md)). Printer credentials go in the OS credential store, never in preset files.
- Dependencies are exact-pinned with hashes, wait out a 14-day quarantine before adoption, and are checked with `pip-audit`.
- Non-planar toolpaths are checked against the toolhead's measured clearance before export. Printer profiles that haven't been measured are marked **UNTESTED**; check the clearance yourself before printing non-planar parts on them.

## Known limitations

- Slicing runs in the app process. A very large or hostile mesh can use a lot of memory or time; "stop slicing" ends the job.
- The G-code reader and user-supplied G-code templates are not exposed in the app yet; both need tighter limits before they are.

Code comments cite the maintainers' private security register as `SEC-nnn`. The register itself is not published.
