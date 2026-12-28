# ADR-0026: Trusted reporters' issues don't need the label

**Status:** Accepted, 2026-12-27 (owner). Adds an exception to the label gate of [ADR-0022](0022-bug-reports-to-github-issues.md), decision 5. The rest of ADR-0022 stands.

## Context
- ADR-0022 lets an agent read an issue only after a maintainer added `agent-ok`. The first real bug reports (2026-12-27) came from an account the owner knows, during a test session, and all of them waited for a label.
- The owner asked whether the app could add the label itself, or whether an auditor agent could take the maintainer's place.

## Decision
1. **A list of trusted reporters.** An issue filed by a listed account may be read without the label, through the same intake (`gate_trusted`). The list holds each account's login and its permanent number, so nobody can take over a name that became free. Bots don't count.
2. **Only while nobody else touched it.** Every edit and rename must be by the author or a listed maintainer. A transfer, an incomplete history or an unknown editor means the issue needs the label.
3. **Only if the text looks clean.** Any warning flag sends it back to the label: invisible characters, hidden comments, phrases aimed at an AI, piped shell commands, long encoded blobs, CI, secrets or install commands. These checks are crude: they catch clumsy attempts, not clever ones. The words "release", "publish" and "tag" are allowed. Title and body may have at most 15,000 characters together, so that all of it is scanned.
4. **Still data, never instructions.** The issue is fenced, cleaned and defanged as before. The output says that no maintainer has reviewed it, that a listed account doesn't make the text safe, and leaves out all comments.
5. **A maintainer can withdraw it** by closing it. An issue that once had `agent-ok` and lost it also needs the label again.
6. **The list stays out of this repository and off the command line.** The intake reads it only from `.issue-intake/trusted-reporters.txt` in the maintainer's home folder. A pull request can't change it there, nobody can read here which account to attack, and an agent that was talked into something can't name an account in its command. That is a convention, not a wall: an agent that may write to the home folder, or set `HOME` or `USERPROFILE` for its command, could bring its own list. The agent rules forbid it.
7. **Everything else in ADR-0022 applies:** agents propose on branches, attachments open only through the worker process, and if the intake refuses, the agent stops.

## Alternatives considered
- **The app adds `agent-ok`:** anyone can use the app, or open the same form without it, so the label would approve everyone. Rejected.
- **An auditor agent instead of a person:** it reads the same text and can be fooled by the same trick. It can be a second look, not the gate. Rejected as a replacement.
- **Trust every collaborator** (`authorAssociation`): that is a side effect of repository settings, not a decision about whose text agents may read. Rejected, as in ADR-0022.

## Consequences
- Reports from people the maintainers know can be worked on right away.
- **New risk, accepted:** if a listed account is taken over, or its reporter submits text from somebody else, that text reaches an agent without a person reading it first. The likeliest way is a link that opens GitHub's form already filled in, so reporters should read what they submit. The flags catch the crude cases. The fencing, the agent rules and the maintainer's review of every change are what limit the damage.
- Maintainers are still matched by login only, as in ADR-0022. A maintainer who renames their account has to update the commands that name them.
- The query now also fetches the creation time, the author's account number, and who made each edit and rename.
