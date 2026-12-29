# Ontology

Fixed vocabulary for logs and the knowledge graph. Add a term here before you use it in code.

## Entity types

| Type | Meaning |
|------|---------|
| Project | A base code repository |
| ProjectVersion | One version of a project (git SHA) |
| Issue | A bug definition |
| IssueVersion | One version of an issue (a diff on one ProjectVersion) |
| Run | One user attempt to fix one IssueVersion |
| User | A person with an account |
| Test | One test case |
| Hint | One tutor answer |
| File | One file in a workspace |
| Agent | An AI coding session |
| Decision | One agreed design decision |
| Document | One file in this repository |
| Repository | A git repository |
| Board | The GitHub project workboard |
| Initiative | Work item larger than an epic |
| Epic | Work item split into stories |
| Story | Buildable work item |
| AuthoringSession | A session where an author creates an issue |
| Review | A decision on an issue draft |
| Session | One running dev box container |
| Snapshot | A saved copy of changed workspace files |
| Port | A listening port in a dev box |
| Volume | A Docker volume that holds one run workspace |
| Job | A background task in the job queue |
| DocPack | Docs for one library version |
| Result | One graded score of a Run |
| Exam | A timed set of rules for one or more Runs |
| Token | A personal access token (for example MCP) |
| Service | One Cerberus process (for example api or worker) |
| Request | One HTTP request to the API |
| Library | A third-party package that writes a log |
| Database | One Postgres database of Cerberus |
| Org | An organization that owns data |
| Membership | The roles of one User in one Org |
| Setting | One preference of a User in an Org |
| Backup | One backup archive of the database and the data files |

## Verbs (predicates)

| Verb | Example triple |
|------|----------------|
| proposes | User/LLM proposes Issue |
| applies | Sandbox applies IssueVersion to ProjectVersion |
| validates | Validator validates IssueVersion |
| verifies | Reviewer verifies IssueVersion |
| starts | User starts Run; Service starts Service |
| edits | User edits File |
| tests | Run tests Test |
| asks | User asks Hint |
| submits | User submits Run |
| scores | Grader scores Run |
| retires | Admin retires IssueVersion |
| decides | User decides Decision |
| creates | Agent creates Document |
| pushes | Agent pushes Repository |
| moves | User moves Initiative to a status |
| recovers | User recovers Run after a crash |
| queues | API queues Job |
| blocks | Guardrail blocks Hint |
| flags | Grader flags Issue or Run |
| revokes | User revokes Token |
| stops | Service stops Service |
| reports | Library reports to Service |
| fails | Request fails in Service; Service fails |
| migrates | Service migrates Database |
| seeds | Service seeds User |
| restores | Service restores Backup |
| syncs | Service syncs Repository |
| builds | Service builds ProjectVersion |
| hibernates | Service hibernates Run |
| resumes | User resumes Run |

## Code file kinds

The sections of a code file use these short names. `code-style.md` gives the form of the section
line and the order. The words are for people who read the code; logs do not use them.

| Kind | Name | Section line | Meaning | Holds data or does work |
|------|------|--------------|---------|-------------------------|
| sch | Schema | `# :::sch:::` | Data classes (Pydantic): fields and their checks; not stored by themselves | Data |
| tbl | Table | `# :::tbl:::` | Database tables as classes; each object is one row | Data |
| err | Error | `# :::err:::` | Error classes with a fixed code and message | Data |
| itf | Interface | `# :::itf:::` | Lists of methods without code (`Protocol`); say what a provider can do | Neither |
| hlp | Helper | `# :::hlp:::` | Small support steps that our own code calls directly | Work |
| bl | Business logic | `# :::bl:::` | Rules or decisions; no database, disk, or network | Work |
| prv | Provider | `# :::prv:::` | Real versions of an interface; they do the job when a caller asks | Work |
| srv | Service | `# :::srv:::` | The steps of one task; can use the database, disk, or network | Work |
| inf | Infrastructure | `# :::inf:::` | Shared technical code that knows no Cerberus rule: database connection, logs, HTTP format | Work |
| fac | Factory | `# :::fac:::` | Builds objects one time, at the start, and gives them to the app | Work |
| dep | Dependency | `# :::dep:::` | FastAPI calls it through `Depends` before the endpoint runs; gives the endpoint what it needs | Work |
| rt | Route | `# :::rt:::` | HTTP or WebSocket endpoints; read the request and call a service | Work |
| app | Application | `# :::app:::` | Starts, stops, or connects the parts of a process | Work |
| tst | Test | `# :::tst:::` | Tests | Work |

How to choose between two kinds that look the same:

| Kinds | Question | Answer |
|-------|----------|--------|
| dep or hlp | Who calls it? | FastAPI, through `Depends(...)`: `dep`. Our own code, with `()`: `hlp` |
| bl or srv | Does it use the database, disk, or network? | No: `bl`. Yes: `srv` |
| bl or hlp | Is it a rule of Cerberus? | Yes, such as a valid blob key: `bl`. No, only a support step: `hlp` |
| fac or prv | Does it build the object, or is it the object? | Builds it: `fac`. Does the job: `prv` |
| itf or prv | Does it have code? | Only method names: `itf`. Real code: `prv` |
| sch or tbl | Is it a database table? | No: `sch`. Yes: `tbl` |
| srv or inf | Does it know what Cerberus does? | Yes, such as users or runs: `srv`. No, only technical work: `inf` |

A sub-kind follows its kind and has its own section line:

| Sub-kind | Name | Section line | Meaning |
|----------|------|--------------|---------|
| sch:::cfg | Settings | `# :::sch:::cfg:::` | Options that the app reads at its start |
| sch:::in | Input | `# :::sch:::in:::` | Data that a caller gives |
| sch:::out | Output | `# :::sch:::out:::` | Data that a caller gets back |
| sch:::ctx | Context | `# :::sch:::ctx:::` | Shared objects that travel together |
| srv:::read | Read | `# :::srv:::read:::` | Only looks things up; changes nothing |
| srv:::write | Write | `# :::srv:::write:::` | Creates, changes, or deletes something |
| srv:::flow | Flow | `# :::srv:::flow:::` | Runs more than one step or service in order |
| srv:::job | Job | `# :::srv:::job:::` | Runs in the background, not from a request |
| tst:::unit | Unit test | `# :::tst:::unit:::` | Tests without a database |
| tst:::int | Integration test | `# :::tst:::int:::` | Tests with a database |
| tst:::hlp | Test helper | `# :::tst:::hlp:::` | Fixtures and fakes that more than one test file uses |

- A class that fits no sub-kind, or more than one, goes under plain `sch`.
- A service that reads and writes is `srv:::write`. A service that mainly calls other services is
  `srv:::flow`.
- The other kinds have no sub-kinds. Add a new one here before you use it in code.
