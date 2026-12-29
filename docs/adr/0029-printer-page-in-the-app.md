# ADR-0029: The Printers tab shows the printer's own web page

**Status:** Accepted, 2026-12-29 (owner: Fluidd in the Printers tab, with its address in the printer's settings).

## Context
- The third tab has been a placeholder since 2026-12-19. Klipper printers such as the Qidi Plus 4 serve a complete control page themselves (Fluidd or Mainsail). Showing it is far less work than building our own, and it is what other slicers do.
- An embedded browser is the largest piece of foreign code an app can take in, and this one shows a page that can heat and move a machine. ADR-0028 allows one network access without an explicit user action, and no more.
- PySide6-Essentials was chosen because it has no browser engine. Shipping Chromium (Qt WebEngine) would mean a new release of Anticline for each of its security fixes.
- Bambu Lab printers have no web page. Their status and camera are reached with an access code over their own protocols.

## Decision
1. **The tab shows the page the selected printer serves**, in Qt's web view on top of **Microsoft Edge WebView2**, which comes with Windows 11 and is kept updated by Microsoft. No browser engine is shipped. New dependency: `PySide6-Addons`, from the same publisher and in the same version as `PySide6-Essentials`. Of its files, the installer gets the three that make up the web view, and the build stops if anything else of it comes along.
2. **The user types the address**, in the printer's settings or in the tab. It is stored in the user's preferences, by printer (`settings.printer_address`): never in a project, a preset, the log or a bug report. No address is guessed or searched for.
3. **Nothing is loaded before the user opens the tab** for a printer with an address. That is the explicit user action. The page is closed when the printer or the address changes, and five minutes after the user left the tab: unseen, its camera picture keeps half a processor core and the printer busy. Five minutes is enough for an upload that was started in it. While it loads, the page is one pixel in the corner and not hidden behind the card: WebView2 decides once, as it starts, whether its page can be seen, and Fluidd doesn't start its camera on a page that can't be.
4. **The page is untrusted:**
   - it runs in WebView2's sandboxed processes, with file access off;
   - it gets no way to call the app, and the app never runs scripts in it, sets cookies or feeds it content (a test looks for that in the code);
   - **it stays on the printer**, compared by scheme, host and port. Anything else, also an address that Qt can't read, is stopped before it shows, and the tab says where the page wanted to go, with a button to open that in the real browser. Links that open a new window do nothing;
   - the address and "not encrypted" stand in a strip that belongs to the app, because a page can look like anything;
   - all environment variables that would make WebView2 use another browser or drop its protections are removed first;
   - what pages store (cookies, settings, cache) goes to a folder of its own in the local profile (`printer-pages`), with a button that deletes it.
5. **For Bambu Lab printers** the tab says that there is no page to show. An address can still be entered, for people who run a tool that has one. A status page of our own is a later decision.
6. **Without WebView2** (some Windows 10 PCs), or if the printer doesn't answer within 15 seconds, the tab says so and offers the real browser. The app never installs WebView2 itself.

## What stays possible
Qt gives no access to these, so they are as in a normal browser:
- The page can send requests to other devices on the network, show JavaScript dialogs, and offer downloads, which go to the Downloads folder.
- Most printers send their page as plain `http`, so someone on the same network can read or change it.
- When the page is stopped from leaving, the request to the other site may have been sent already. Its answer never shows.
- A printer that allows every device on the network to control it (Moonraker's usual setting) does so with or without this tab.
- WebView2 policies in the Windows registry apply. Whoever can write those already controls the account.

## Alternatives considered
- **Qt WebEngine:** the same on every system, but about 200 MB of Chromium to ship and to keep patched.
- **Only a button that opens the browser:** no new code to trust. It stays as the fallback.
- **Our own page on Moonraker's API:** needed anyway for sending prints, but months behind what Fluidd shows today.

## Consequences
- The app shows something it doesn't control. What the page does to the printer is between the page and the printer; the slicer's safety gate has no part in it.
- `ui.web_view` is the only module that may use Qt's web view (`tests/test_network_imports.py`).
- Qt WebView is new for desktop programs (Qt 6.11), so a Qt update needs a look at this tab: what stops the page from leaving relies on Qt reporting an address before it shows.
- Sending a sliced plate to the printer from the app is not part of this.
