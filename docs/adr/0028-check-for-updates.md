# ADR-0028: The app checks for updates when it starts

**Status:** Accepted, 2026-12-28 (owner: on by default at startup, with "Not today" and "Ignore this update").

## Context
- Betas come out every few days, and testers keep running old ones. Nothing in the app says that a newer version exists.
- Until now the rule was "no network access without an explicit user action". A check at startup breaks it, so the rule needs an exception that is as small as possible.
- The installer isn't signed yet. Downloading and running an update automatically would train people to trust an unsigned file, and would make the release page a way into every PC.

## Decision
1. **At startup, the app asks GitHub's public list of Anticline releases for the newest version**, at most once a day, in the background. If GitHub can't be reached or is busy, the next start tries again. This is on by default, with a switch in Preferences. "Check for updates" does the same on demand.
2. **It only tells; it never downloads or installs.** If there is a newer version, the notice strip under the top bar shows it with four choices: **Download** (opens the release page in the browser), **Not today** (quiet until the next day), **Ignore this update** (quiet until an even newer version), and close.
3. **What leaves the PC:** one HTTPS request to `api.github.com` with the app's name and version as user agent. No project, printer, account or machine data, no identifier, no cookies. GitHub sees the IP address, as with any visit. The README, SECURITY.md and Preferences say so.
4. **The answer is untrusted data:**
   - one fixed address, certificate checked, no redirects to other hosts, short timeout, capped size, strict decoding;
   - only a version number that fits our own pattern is used;
   - the page it opens is built from our fixed address and that number, never from a link in the answer;
   - no text from the answer is shown.
5. **Failure is silent at startup** (offline, blocked, rate limit) and a plain message when the user asked.
6. **Never** from the command line, in smoke runs or in tests.

This is the only exception to "no network access without an explicit user action". Another one needs its own ADR.

## Alternatives considered
- **Off until the user agrees once:** kinder to privacy, and what was proposed first. The owner chose on by default, because testers would miss it.
- **Downloading and installing by itself:** not before the installer is signed.
- **Only a menu entry:** nobody presses it.

## Consequences
- Testers hear about fixes on the day they come out.
- The app contains a network client for the first time. It gets a security review, and later code can't use it for anything else without a new decision.
- A release that is published by mistake is announced to everyone. Drafts are not in the public list, so nothing shows before the owner presses Publish.
