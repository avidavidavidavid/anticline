# AI agents

Anticline is developed with help from AI coding assistants. They do research, prototypes, routine implementation, tests and documentation. They never replace review:

- **Every change is reviewed by the maintainer** before it is merged, whoever or whatever wrote it.
- **Every commit passes the same gate:** the pre-commit hook (ruff, format, strict mypy, fast tests), plus the slow tests of the touched packages before a merge.
- **Security-sensitive changes** (file parsing, the worker process, network, process execution, G-code output) get an extra security review.
- **Decisions stay with people.** Agents don't invent stages, ADR decisions or maintainer decisions; they stop and ask.

**Where the agent rules are:**
- [AGENTS.md](../../AGENTS.md): rules for any coding agent (OpenCode, Aider and others), including where files go.
- [CLAUDE.md](../../CLAUDE.md): the same rules for Claude Code.
- [`.claude/agents/`](../../.claude/agents/): Claude Code subagent definitions (reviewer, test writer, doc writer, researcher, spike builder, security auditor).

Contributors may use AI assistants too. An AI-assisted pull request is welcome and is reviewed like any other; see [CONTRIBUTING.md](../../CONTRIBUTING.md).
