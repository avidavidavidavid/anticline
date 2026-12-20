# Installer and code signing for a Windows release

Purpose: choose an installer tool and a signing route so Anticline installs without "unknown publisher" and with little SmartScreen friction.
Date: 2026-12-19. Prices are USD and were read from vendor pages on that date. Anything not confirmed is marked **unverified**.

Context: PyInstaller onedir (about 143 MB zipped, unsigned, `packaging/anticline.spec`). AGPL-3.0-or-later. One maintainer, an individual in New York, no company. No CI workflows exist yet (`.github/workflows` is absent).

## 1. How trust works on Windows (short)

- Two signals: publisher reputation (is it signed, by whom) and file-hash reputation (SmartScreen).
- A signed file still shows a SmartScreen warning at first. The publisher name is shown instead of "Unknown publisher".
- Reputation builds with clean downloads. Microsoft says it can take "several weeks and hundreds of clean installs". There is no way to submit for review for consumers.
- EV certificates no longer bypass SmartScreen. Do not pay extra for EV.
- Reputation carries across versions only if the same signing identity is used.
- Windows 11 Smart App Control can block unsigned executables outright.
- Sign every exe, dll and pyd you ship, plus the installer itself.
- Source: [SmartScreen reputation for app developers](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation) (page updated 2026-08-17).

## 2. Installer tooling

| Tool | Per-user and per-machine | Start menu, uninstaller | Upgrades | `.anticline` association | GitHub Actions | Verdict |
|---|---|---|---|---|---|---|
| Inno Setup | Both, chosen by `PrivilegesRequired` (`lowest` for per-user, or `PrivilegesRequiredOverridesAllowed` to let the user pick) | Built in | Same `AppId` upgrades in place | `[Registry]` entries, or `ChangesAssociations=yes` | `iscc` runs on `windows-latest`. Install with choco or winget | **Recommended** |
| NSIS | Both, via scripting | Built in | Manual scripting | Script it by hand | Works | More scripting, no gain |
| WiX (MSI) | Both | Built in | Major-upgrade rules | Yes | Works, .NET tool | Heavy XML, steep learning curve |
| MSIX | Per-user by design, container model | Built in | Automatic | Yes, manifest | Works | Runs in a virtualised container. Risky for an app that spawns a sandboxed worker and reads and writes user files. **Unverified** for this app |

Why Inno Setup for a solo maintainer:
- Free, one `.iss` script, plain text, easy to review.
- Handles a onedir folder with one `[Files]` line (`Source: "dist\Anticline\*"; Flags: recursesubdirs`).
- Per-user install to `%LOCALAPPDATA%\Programs\Anticline` needs no admin prompt. That also keeps updates simple.
- Silent switches `/VERYSILENT` work, and winget knows the `inno` type.
- `SignTool=` and `SignedUninstaller=yes` sign the installer and the uninstaller.
- Source: [Inno Setup docs](https://jrsoftware.org/ishelp/). Specific directive behaviour is from the docs and my knowledge, not re-checked today (**unverified** in detail).

Notes for the worker re-launch: the exe re-runs itself with a flag. The installed path must be stable and writable-by-user-only. A per-user install satisfies that. A per-machine install under `Program Files` is also fine.

## 3. Signing options for an individual

| Option | Removes "unknown publisher" | Cost | Fit |
|---|---|---|---|
| Azure Artifact Signing (was Trusted Signing) | Yes. The certificate subject is your legal name, city and state | Basic $9.99 per month (5,000 signatures). Premium $99.99 per month | Good: individuals in the US or Canada qualify |
| SignPath Foundation | Yes, but the publisher shown is "SignPath Foundation" | Free | Possible, with caveats below |
| Certum open source certificate | Yes. Shows "Open Source Developer, <your name>" | About EUR 69 for the first year with card and reader. **Unverified** for renewals | Works, but a hardware card makes CI awkward |
| Standard OV certificate | Yes | Commonly roughly $200 to $400 per year. **Unverified**, not checked today | Costly, and a hardware token is required |

### 3.1 Azure Artifact Signing
- Individual developers must be located in the United States or Canada. You qualify.
- Identity validation: a Verified ID from AU10TIX (government ID plus a face check) in Microsoft Authenticator. The name and address must match your Azure billing account, whose type must be "Individual".
- Needs a paid Azure subscription. Free, trial and sponsored subscriptions are rejected.
- Validation takes 1 to 30 business days.
- The certificate is short-lived, held in Microsoft's service, and never given to you. There is no hardware token. CI signs through SignTool plus a dlib, or the GitHub Action.
- It does not issue EV and will not.
- Billing is the full monthly amount for the tier, not pro-rated.
- Reputation: SmartScreen reputation accumulates with downloads, like any OV certificate. Microsoft calls this service its recommended non-Store route.
- Risk: the certificate is renewed automatically while the identity validation is valid. If validation expires, signing stops. Re-validate on time.
- Sources: [quickstart](https://learn.microsoft.com/en-us/azure/artifact-signing/quickstart), [FAQ](https://learn.microsoft.com/en-us/azure/artifact-signing/faq), [pricing](https://azure.microsoft.com/pricing/details/artifact-signing/) (the page showed no figures in my fetch; $9.99 and $99.99 come from the SmartScreen doc above and search snippets of Microsoft's FAQ).

### 3.2 SignPath Foundation
- Free for qualifying open source projects.
- Terms: an OSI-approved licence for all components, with no commercial dual-licensing. AGPL-3.0 is OSI-approved, so it qualifies. The terms do not exclude it.
- The project must not contain proprietary components. System libraries are exempt.
- Executables need a verifiable reputation and active maintenance. A brand-new project with few users may be refused. **Unverified** how strict this is today.
- Builds must be automated from the public source, normally on GitHub Actions, so SignPath can verify provenance. All team members need MFA.
- You must publish a code signing policy page and the line "Free code signing provided by SignPath.io, certificate by SignPath Foundation".
- Publisher name on the prompt is "SignPath Foundation", not you. Reputation is shared with other projects that use that certificate. That helps new projects with SmartScreen.
- Large bundled binaries (Qt, OCP, wgpu) are third-party code. Check that SignPath accepts signing a build that includes them. **Unverified**.
- Source: [SignPath Foundation terms](https://signpath.org/terms), [signpath.org](https://signpath.org/).

### 3.3 Certum open source code signing
- Cheap, issued to individuals after ID check. Open source proof is required (a public repo with an OSI licence). Details **unverified**.
- Shop lists the set (card and reader) at EUR 69 gross and a "code only" version from EUR 69. Validity is 1 year. From 2026-02-27 the maximum validity of any code signing certificate is 459 days.
- The private key lives on a card or in the SimplySign cloud app, which needs an interactive login. CI signing is awkward. Signing by hand on your PC at release time is realistic for a few releases a year.
- Source: [Certum open source code signing](https://shop.certum.eu/open-source-code-signing-code.html).

### 3.4 Standard OV
- Same trust as above. Since 2023 the private key must be on hardware (token or HSM) or in a cloud HSM, so CI is harder and prices run higher. **Unverified** for 2026 prices. Not recommended given 3.1.

## 4. Microsoft Store

- A Store listing removes SmartScreen and "unknown publisher" entirely. Microsoft re-signs the package with its own certificate.
- Cost: Microsoft announced zero registration fees for individual developers in September 2025 ([blog](https://blogs.windows.com/windowsdeveloper/2025/09/10/free-developer-registration-for-individual-developers-on-microsoft-store/)). Older pages list about $19 one time. Company accounts are about $99. Whether the free path applies to a New York individual depends on the sign-up flow. **Unverified**.
- MSIX route: the Store re-signs, so you do not need your own CA certificate for submission. Win32 apps, including WPF and WinForms, are accepted. A PyInstaller onedir folder can be wrapped with the MSIX Packaging Tool or `makeappx`. Nothing says PyInstaller is excluded. **Unverified**: no project report found.
- Certification takes up to about three business days per submission.
- Win32 (EXE or MSI) listing: the Store hosts a link to your installer on your own URL. Microsoft requires that installer to be signed with a trusted CA certificate. **Unverified** here, so check the current policy before relying on it.
- Costs for us: MSIX container restrictions (see section 2), extra packaging work, review delays, and a listing page to keep up. The Store is a good second channel, not the first step.
- Sources: [SmartScreen doc](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation), [account fees](https://learn.microsoft.com/windows/uwp/publish/account-types-locations-and-fees).

## 5. winget

- winget does not need a signed installer, but SmartScreen and Defender scans are run on submission. A signed installer passes more smoothly. Installers must support silent install. Inno Setup does.
- Steps:
  1. Publish a GitHub Release with a versioned, stable installer URL.
  2. `winget install wingetcreate`, then `wingetcreate new <installer-url>`. It fills in the hash and type (`inno`) and offers to open the pull request to `microsoft/winget-pkgs`.
  3. Pick a package id like `Anticline.Anticline`. It must be unique. Publisher and name should match Add or Remove Programs.
  4. Bots validate the PR (install test, scan). Reviewers merge it.
  5. Later releases: `wingetcreate update Anticline.Anticline --urls <url> --submit`, or the `winget-releaser` GitHub Action.
- winget downloads the installer and checks its hash, so users get a clean install. SmartScreen applies less to winget downloads. **Unverified**.
- Source: [Create your package manifest](https://learn.microsoft.com/en-us/windows/package-manager/package/manifest) (updated 2026-12-18).

## 6. Recommended path

| Step | Do | Cost | Time |
|---|---|---|---|
| 1 | Write `packaging/anticline.iss` (Inno Setup, per-user, Start menu, uninstaller, `.anticline` association, same `AppId` for upgrades). Build it locally and test install, upgrade, uninstall, and the worker re-launch. | $0 | 1 to 2 days |
| 2 | Add `.github/workflows/release.yml` on `windows-latest`: `uv sync`, PyInstaller, `iscc`, upload to a GitHub Release on tag. Unsigned at first. | $0 | 1 day |
| 3 | Start Artifact Signing: Azure pay-as-you-go account (type Individual), set the legal name and address, create an account (Basic), start identity validation. Validation runs while you do the rest. | $9.99 per month | 1 hour, then 1 to 30 business days of waiting |
| 4 | Add the sign step to CI: sign every exe, dll and pyd in the onedir, then the installer and uninstaller, with a timestamp. Use `azure/artifact-signing-action` or SignTool plus dlib, with OIDC login to Azure. Do not edit files after signing. **Unverified** action name, check the docs. | included | 1 day |
| 5 | Submit to winget-pkgs with `wingetcreate`. Automate later updates with the release action. | $0 | 1 hour, plus review days |
| 6 | Optional, in parallel: apply to SignPath Foundation as a free fallback if Azure validation fails. Publish a code signing policy page. | $0 | days to weeks |
| 7 | Later, optional: add an MSIX Store listing for zero warnings. | $0 to $19 | days |

Notes:
- Expect SmartScreen prompts for the first weeks even when signed. Tell early users in the README and release notes.
- Keep one signing identity for all releases so reputation carries over.
- Keep the zip as a portable download. Sign its exe files too.
- Changes to `packaging/anticline.spec`: none required, but set version info in the exe (company, product, version) and ship a real `.ico`. Use `contents_directory` consistently so the installer path is stable.
- Record signing secrets and Azure role assignments in the private security register (project rule). Use OIDC federation, not a stored client secret.
- Add a decision record (ADR) once the owner picks the signing route, since changing identity later resets reputation.

## 7. Open questions

1. Does the individual billing account in New York pass AU10TIX validation without a business? Docs say yes. Confirm by trying.
2. Does the Store fee waiver apply to this account?
3. Does SignPath accept a new project with a large bundled Qt and OCP tree?
4. Exact current OV prices.
5. Whether an MSIX container breaks the worker re-launch and file access. Needs a spike if the Store is wanted.
