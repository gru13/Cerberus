# Commit and pull request style

Mandatory for every commit and pull request in this repository, by people and AI sessions. The `commit` skill
(`.claude/skills/commit/SKILL.md`) gives the steps; this file holds the rules.

## Ask first, every time

- Never commit, stash, amend, or rewrite history without a clear OK for that specific change.
- Show the full commit message and the list of files to stage. Then ask: "Do you want me to stage these files and commit them with this message?"
- An OK for one commit does not carry to the next.
- Never push. Never commit directly to `main`.

## Title

- Form: `type : short summary`. Lowercase, a space on each side of the colon, present tense, about 70 characters or fewer.
- Types: `feat`, `fix`, `refactor`, `docs`, `sql`, `style`, `chore`, `test`.

## Body (required)

Short, plain sentences. These nine sections are the default shape. Keep to it where it fits, and adapt it to the change:

- Drop a section that has nothing to say, rename one, or add one that the change needs.
- Keep the order of the sections that stay.
- Always say what changed and why, which checks ran with their real results, and what is not verified.

1. **Problem**: what was wrong or missing, and who it affects.
2. **Cause**: why it happened, with file and function names.
3. **Change**: what changed, file by file and function by function.
4. **Pattern reused**: the existing code the change follows.
5. **Behaviour**: what users or callers see before and after.
6. **Boundary cases**: edge cases handled (allowed, not allowed, no role, empty result, same name, and so on).
7. **Performance**: extra cost per request and memory effect. Use measured numbers only.
8. **Tests**: tests added or changed, the exact command run, and its real result.
9. **Not verified / follow-up**: anything unchecked and any later work.

## Rules

- Branch names: `fix/<topic>`, `feat/<topic>`, `refactor/<topic>`.
- One change per commit. Code, tests, and docs for one change go together.
- Run the relevant checks before committing. Do not commit failing tests. Report real results and do not claim checks that did not run.
- State only measured or read facts. No invented numbers.
- Use neutral words for people ("they", "the viewer's"). Do not guess pronouns.
- End with the `Co-Authored-By` trailer from the session reminder.
- Stage named files only. Never `git add .`. Do not stage scratch files, perf results, indexes, or secrets.

## Pull requests

- The title has the same form as a commit title: `type : short summary`.
- The description uses the same default shape, with `##` headings, and adapts in the same way. It covers every commit in the pull request.
- Put `Closes #<n>` for each linked issue before the Problem section. The `linked-issue` check needs it.
- Keep attribution lines that the session requires: at the top and at the end of the description.
- `.github/pull_request_template.md` holds the empty form.

## Commit template

The default shape. Adapt the sections to the change.

```
type : short summary

Problem
...

Cause
...

Change
- path/file.py: ...

Pattern reused
...

Behaviour
...

Boundary cases
- ...

Performance
...

Tests
Command: ...
Result: ...

Not verified / follow-up
- ...

Co-Authored-By: <from the session reminder>
```
