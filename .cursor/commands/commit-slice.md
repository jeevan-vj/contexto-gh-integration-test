# Commit Slice

Create a clean commit for only the current slice when the user has asked to commit.

## Steps

1. Review repo state:
   - `git status --short`
   - `git diff` (staged + unstaged)
   - `git log --oneline -10`
2. Stage only files that belong to the current slice.
3. Draft a concise commit message focused on why the change exists.
4. Commit using HEREDOC message formatting.
5. Run `git status` and report result.

## Safety rules

- Never commit unrelated changes.
- Never push unless user explicitly asks.
- Never use force push or destructive git operations.
- If pre-commit modifies files, include those changes and create a new commit only when appropriate.

## Output

- Commit hash
- Commit title/body
- Staged file list
- Remaining unstaged files (if any)
