# Code style

Mandatory for all code in this repository (`api/`, `agent/`, `web/`). The checks in
`api/scripts/style_check.py`, ruff, ty, and clippy enforce most rules. Agents and people read code
the same way: header first, body only when needed.

## Keep it simple, keep the structure

This rule comes first. Simple code has fewer moving parts. It does not have less structure or less
protection.

- Pick the simplest code that does the whole job. A person with basic Python can follow it.
- Use strong code where a mistake cannot be undone or lets someone in: replacing data, passwords,
  database access, and unpacking files. Use plain code in other places, such as logs, settings,
  printing, and reading values.
- Add an extra step, flag, file, class, or setting only for a problem that is real now. A `Why:`
  comment names that problem.
- Do each thing in one place. This is also true for a protection.
- Keep the structure: the folders, the file layout, the section lines, the interfaces, and the
  function headers.
- Do not remove a safety check, error handling, validation, or a test to make code shorter. When
  simple and safe do not agree, choose safe.
- Tests prove that code is strong. More lines do not.
- Each review asks two questions: "Is it safe?" and "Is there a simpler way?" Ask both before you
  show the code to the owner.

Example: a function that must undo its moves keeps a list of them and goes back through the list.
It does not write marker files. A test makes each move fail and checks that the old files are back.

## 1. Signatures

Every function has a full signature: a type on every parameter and on the return value.

| Language | Rule | Check |
|---|---|---|
| Python | Full type hints, including `-> None` | ruff `ANN`, `ty check` |
| Rust | Types are required by the language; public items need `///` docs | `missing_docs` lint |
| TypeScript | `strict` mode; explicit return types on exported functions | tsconfig `strict`, ESLint |

## 2. Function header

Every function starts with a header in a fixed shape:

1. **Summary line**: one sentence, imperative, ends with a period.
2. **Tags**, each on its own line, always starting with the same word.

| Tag | Required | Says |
|---|---|---|
| Summary line | Every function | What it does |
| `Functional:` | Every function longer than 3 lines | Behavior as the caller sees it |
| `Technical:` | Every function longer than 3 lines | How: algorithm, syscalls, complexity, key libraries |
| `Limits:` | When a bound exists | Max sizes, counts, timeouts, retries |
| `Errors:` | When it can fail | Each error class and when it happens |
| `Invariants:` | Optional | What is true before and after |
| `Why:` | Optional | Why a non-obvious choice was made |
| `Perf:` | Hot paths | Back-of-the-envelope cost (network, disk, memory, CPU) |

Functions of 3 lines or fewer need only the summary line. Test functions need only typed
signatures; the test name is the summary.

Python:

```python
def apply_patch(workspace: Path, patch: Patch) -> ApplyResult:
    """Apply one issue patch to a run workspace, in order.

    Functional: Fails the session with a clear reason if any hunk is rejected.
    Technical: Runs `patch -p1 --forward` as root via docker exec; O(hunks).
    Limits: Patch <= 3 files, <= 30 lines; exec timeout 10 s.
    Errors: PatchRejectedError (a hunk fails), SessionGoneError (container stopped).
    """
```

Rust:

```rust
/// Apply one issue patch to a run workspace, in order.
///
/// Functional: Fails the session with a clear reason if any hunk is rejected.
/// Technical: Runs `patch -p1 --forward`; O(hunks).
/// Errors: `PatchError::Rejected`, `PatchError::SessionGone`.
pub fn apply_patch(workspace: &Path, patch: &Patch) -> Result<ApplyResult, PatchError> {
```

TypeScript uses the same tags inside `/** ... */`.

### Short comment above the header

A function with a guarantee or a tricky part also gets a comment of two to four words directly
above it. The four parts then go from the promise to the details, and no part repeats another:

| Part | Says |
|---|---|
| Comment above | The promise, or the one thing to remember. Never the name again |
| Summary line | What it does |
| `Functional:` | What the caller can rely on |
| `Technical:` | How it works inside |

```python
# whole file or nothing
def _write(root: Path, key: str, data: bytes) -> None:
    """Write the blob to a temporary file, then move it to its key.

    Functional: A reader never sees a part of a blob. A failure keeps the old blob.
    Technical: Makes each directory with mode 0700 (mkstemp gives 0600), then `os.replace`.
    """
```

- A small, clear function, such as `_is_local`, has only the summary line. The tag rules do not
  change: a function longer than 3 lines still needs `Functional:` and `Technical:`.
- A class gets the comment when its name does not make its role clear, for example
  `# build functions, not objects` above `ModuleProviders`.

## 3. One intent per file

- The first line of every file states its intent: Python module docstring `"""Intent: ..."""`,
  Rust `//! Intent: ...`, TypeScript `/** Intent: ... */`.
- If the intent needs "and", split the file.
- Size flags (soft):

| Flag | Trigger | Result |
|---|---|---|
| Size warning | More than 200 lines | Warning: consider a split |
| Size limit | More than 300 lines | Failure, unless the file header has `Why: <reason it stays one file>` |
| Intent | The Intent line contains " and ", or the file is named `utils`, `helpers`, `misc`, `common` | Warning |
| Breadth | More than 12 functions in one file | Warning |
| Mixed layers | One file has both HTTP routes and database queries | Warning: routes in `router.py`, queries in `service.py` / `models.py` |

- Functions have a hard limit of **70 lines**.

### File layout (Python)

Every file has the same order. Two kinds of comment line show it:

- A **group line** starts each group, with 20 `=` on each side of the name.
- A **section line** tells the kind of one item: `# :::<kind>:::`, or
  `# :::<kind>:::<sub-kind>:::`. The kinds, and sub-kinds such as `sch:::out`, are in
  [`ontology.md`](ontology.md#code-file-kinds). In `DATA` and `CORE`, each top-level class,
  function, and `type` alias has its own section line, also when the item above has the same kind.
  It goes directly above the item and its decorators, with no blank line between. A short comment
  goes below it.
- `INTERFACES` and `HELPERS` can hold only one kind, so they have the group line but no section
  lines.
- Methods, nested functions, and constants have no section line.

| Order | Group | Group line | Sections |
|---|---|---|---|
| 1 | Intent line, imports, constants | none | none |
| 2 | Data | `# ==================== DATA ====================` | `sch`, `tbl`, `err` |
| 3 | Interfaces | `# ==================== INTERFACES ====================` | `itf` |
| 4 | Helpers | `# ==================== HELPERS ====================` | `hlp` |
| 5 | Core | `# ==================== CORE ====================` | `bl`, `prv`, `srv`, `inf`, `fac`, `dep`, `rt`, `app` |
| 6 | Tests (test files only) | none | `tst` |

```python
# ==================== DATA ====================


# :::sch:::cfg:::
# build functions, not objects
class ModuleProviders(BaseModel): ...


# ==================== HELPERS ====================


def _is_local(settings): ...


# ==================== CORE ====================


# :::fac:::
def build_providers(settings, factory, modules): ...


# :::dep:::
def get_providers(connection): ...


# :::dep:::
type ProvidersDep = Annotated[Providers, Depends(get_providers)]
```

- Put plain `sch` first, then its sub-kinds, as long as each name comes before the code that uses it.
- Show only the groups that the file has. A file with one group has no group line, so there each
  item has its section line, also `itf` and `hlp`. A file with one kind that its name already
  tells, such as `errors.py`, needs no section line.
- Test files have no group line. They have one section line for each kind, above its first item.
- Section 2 tells when a class or function also gets a short comment above it.
- When Python needs a name earlier, move only that name. An object that the file builds, such as
  `app = create_app()`, goes last.

How it helps:

- A reader sees at once which code holds data, and which code does the work. The group lines
  show it while scrolling.
- `rg -A3 '# :::sch' api` lists each data class with its name, and `rg -A3 '# :::srv:::read' api`
  lists each function that only reads.
  Files such as `schemas.py` and `errors.py` are found by their name.
- `rg '= HELPERS =|# :::hlp' api` finds the helpers. Use `INTERFACES` and `itf` for the interfaces.
- Each item tells its own kind, so nobody has to scroll up to find it.

Older files: do not change them all at one time. When a change touches an older file, bring the
whole file to this layout in the same change, also the parts that the change does not touch.

### Folders (Python)

- Make one folder for each topic, such as `health/` or `identity/`. Do not make one big folder for a
  kind of code, such as `services/` or `schemas/`.
- Use the same file names in every folder: `router.py`, `schemas.py`, `models.py` (database
  tables), `service.py`, `jobs.py`, and `errors.py`. [`architecture.md`](architecture.md) shows
  the shape. Give a different part a name that tells its job, such as `checks.py`.
- Make only the files that the folder needs. Combine very small files that belong together, but
  keep the errors of a module in its `errors.py`.

## 4. Data: Pydantic (Python)

- All structured data is a Pydantic v2 model: request and response bodies, config, events, job
  payloads, agent protocol messages, LLM inputs and outputs. No raw `dict` or `TypedDict` crosses
  a function or module boundary.
- Default config: `model_config = ConfigDict(extra="forbid", frozen=True)`. Relax it only with a
  `Why:` line.
- Settings use `pydantic-settings`. Agent protocol models are generated from
  `protocol/agent.v1.schema.json`.
- SQLAlchemy models stay separate. Convert between SQLAlchemy and Pydantic only in `service.py`.

## 5. Errors

Python:

- Every error is a subclass of `cerberus.errors.CerberusError`. Each subclass sets a fixed `code`
  (dotted, e.g. `sandbox.patch.rejected`), a fixed STE100 `message`, and an `http_status`.
  Variable data goes in `details`, never in the message.
- Each module keeps its errors in its own `errors.py`.
- Never raise a built-in exception (`Exception`, `ValueError`, `RuntimeError`, ...) from `src/`.
- Catch narrowly. No `except Exception:` and no `except: pass`. Only boundary code (CLI entry,
  request middleware, job runner) may catch broadly, with `# noqa: BLE001` and a `Why:` comment.
- Keep the cause: `raise PatchRejectedError(details=...) from exc`.
- List every raised error in the function's `Errors:` tag.
- Never put secrets, keys, tokens, or full user code in an error or its details.
- The API maps `CerberusError` to problem+json with its `code` (story 8.1.3).

Rust:

- `thiserror` enums per module; `anyhow` only at the binary edge.
- No `unwrap()`, `expect()`, or `panic!` outside tests (clippy `unwrap_used`, `expect_used`).

## 6. Rules from TigerStyle

Adapted from [TigerStyle](https://github.com/tigerbeetle/tigerbeetle/blob/main/docs/TIGER_STYLE.md)
(TigerBeetle's style guide, read 2026-11-25). Summaries are in our own words.

| Rule | How we apply it |
|---|---|
| Hard limit of 70 lines per function | Checked by `style_check.py` and clippy `too_many_lines` |
| Assert arguments, return values, pre/postconditions, invariants; average at least two assertions per function | Rust: `assert!` / `debug_assert!`. Python: explicit checks that raise a `CerberusError` (plain `assert` disappears under `-O`); `assert` only in tests |
| Split compound assertions; assert what you expect and what you do not expect | One condition per check; check both valid and invalid cases |
| Put a limit on everything | Every loop, queue, retry, timeout, and size has a bound, written in `Limits:` |
| Simple, explicit control flow; no recursion | No recursion in the agent; split compound conditions; state invariants positively |
| Always say why; comments are full sentences | Capital letter and full stop; `Why:` for non-obvious choices |
| Do not abbreviate; units and qualifiers go last | `timeout_ms`, `latency_ms_max`, `retry_count_max` |
| Hard limit of 100 columns | ruff `line-length = 100`; rustfmt `max_width = 100` |
| Zero technical debt | Every `TODO` names an issue: `TODO(#123): ...` |
| Back-of-the-envelope performance sketches | `Perf:` tag on hot paths (relay, PTY, snapshot store) |
| Few dependencies | Add a dependency only with a reason in the PR; prefer the standard library |

Not adopted (Zig-specific): static memory allocation after startup, comptime assertions.

## 7. Reading code with `rg` (for agents)

```bash
rg -m1 -n 'Intent:' api agent web                      # map of every file's intent
rg -n -A6 'def apply_patch|fn apply_patch' api agent   # one function: signature and header only
rg -n '^\s*(Functional|Technical|Limits|Errors):' api  # all headers in an area
```

Task `repo: outline` prints every file's intent and every function's summary line.
