@AGENTS.md

# Claude Code specifics

- AGENTS.md above is the project's instruction file; keep facts there, not here, so every agent reads the
  same.
- Answer Khaled in Arabic (Egyptian is fine); write code, comments, docs and commit messages in English.
- When a prompt names a MASTER_PLAN.md step, follow that file's "Executor rules" and end with its report
  format.
- Throwaway scripts (analysis, screenshots, checks) go in the session scratchpad, never in the repo.
- Memory under ~/.claude holds preferences only; facts about the code belong in AGENTS.md or docs/.
- Before re-running the full suite, finish the whole batch of changes: run the full checks once at the end.
