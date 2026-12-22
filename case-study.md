# Circle Kingdom: a multi-agent reasoning engine that drives other software, read from its own release notes

By Daniel Accatino · Zerda Studio

## The question

Circle Kingdom, a reasoning engine, is a multi-agent system written in Python; its release notes run from July to
November 2026. Its agents reason in turns, each with a fixed role, share a long-term vector memory, and can give
orders to other software through a declared command manifest. It has run in production against live model providers,
and it has sent orders, end to end, to a second, connected production system.

Its work was closed with release notes, written by the agents that did the work, for its architect.
There are 110 notes that touch Circle Kingdom, out of 178 in the whole project.

**What did it take to build it, as those notes record it: what was built, how it was checked, and what went wrong
on the way?**

This case reads the notes and counts what they say. It does not re-run anything: the notes are the system's own
record of what was done, decided and measured. Only its last section draws a conclusion.

## The system in one page

**Figures.** A circle is a short debate between language-model roles, each with its own prompt and its own model:

| figure | what it does |
|---|---|
| Oracle | the only one that gives a verdict; opens the full circle and closes every circle |
| Elder | brings knowledge; the only figure with direct access to the vector memory |
| Kid | the critic; attacks the position as it stands when its turn comes |
| Consul | never a judge: compresses, reorders, writes the closing brief |
| Muse | turns finished debates into memory: proposes patterns, and a Kid checks them before they are stored |

**Formations.** Five debate templates, shared by every use of the system: Main (Oracle, Elder, Kid, Oracle),
Kid Circle and Elder Circle (three turns, named after who opens), Training (builds memory from new material) and
Super (an Elder Circle whose verdict becomes the input that a Kid Circle attacks). A formation is a template, not a
copy: a **box**, an isolated context with its own or a shared memory, its own prompts and policy, dresses it with
extra text per role and reference files per role.

**Memory.** Patterns live in SQLite with vector search (`sqlite-vec`). An embedding chain with fallbacks, a reranker,
an epistemic status per pattern (active, quarantined, deprecated), and deduplication that decides between ADD,
UPDATE and MERGE. An overwritten pattern keeps its previous text as an archived row.

**Routing.** No figure talks to a provider directly. A router chooses model and provider per role, falls back along
a chain, opens a circuit breaker on a failing model, switches the debating roles between a premium and a standard
grade, and records cost and tokens of every attempt, failed ones included.

**Size.** 34 production modules, 27,901 lines of Python, counted on 11 December 2026. The memory layer and the
routing layer were rewritten as standalone libraries and published on PyPI, as `zerda-vector-memory` and
`zerda-llm-router`.

## Circles as data

The five formations are mute: they reason, but they cannot give an order. Only **custom circles** can, and a
custom circle is not code. It is one entry in a catalogue: a `CircleSpec` that declares the formation, the box, the
target system, the prompts it adds to each role, the data each role receives, and how much of the input the later
figures see. One function, `run_pro()`, runs every entry. Thirty custom circles would be thirty catalogue rows.

Three entries are in the catalogue:

- **the tower circle** is built to read the failure reports of the connected system and decide, item by item, what
  to order;
- **the news circle** is built to read the connected system's activity log and write a verdict into its box;
- **the recruit circle** is built to read a scan of the model market (411 models in the scan of 24 August) and
  propose which models the system should take on.

Two pieces guard every circle, and both were built after measuring the problem first:

- **The Guardian** holds the definition of an *empty* circle in one place, with no import from the rest of the
  system. Before a circle spends anything it checks that at least one input has substance and that the producer has
  not declared "nothing happened"; during the run, a figure can declare `SUBSTANCE: ABSENT` and stop it. The measure
  that started it, on 5 August: an input queue at zero produced 84 characters, not an empty string, and an empty turn
  did not stop the circle.
- **The Notary** is the exit point of every circle. It reads how the run ended (completed, stopped before spending,
  stopped mid-run, cancelled at shutdown) and files the failures where the catalogue says, with the turns done and
  the cost spent.

## Driving another system

**The manifest.** The commands a target system accepts live in one shared table. When a custom circle declares a
target, the Oracle's closing turn sees that system's command manual and can end its verdict with a block of orders.

**The Lawyer.** Each catalogue entry with a target also declares a whitelist: which of the target's commands this
circle may give. The tower circle may give 7 of the 9 commands a circle could give to the connected system (the
other 6 of its 15 run only locally). A command outside the list was refused on its own, with the reason filed, and
the rest of the block went through.

**The bridge.** A figure called the Prince carried the orders to the connected system's mailbox, and that system
executed them. On 5 August an independent external audit attacked the chain where the project's own test suites
did not reach, with hand-built messages, edge cases of the admission check and load on the admission queue, and ran
the whole chain end to end: Oracle, Prince, the signed HTTP entry point, the connected system's log. It held: a
replayed order was refused, a forged sender was caught, and the entry point marked each order with where it came
from. The same audit found five defects; all five were reproduced on the delivered code before they were
corrected.

**The Garrison** is built to decide *when* a custom circle opens: it collects the incoming messages for each
catalogue entry and releases them by count, by a minimum pause between two openings and by a maximum wait, with one
state file per entry it watches. It does not run circles and does not call anyone.

**In production.** The connected system's first real batch ran on 1 October: the circle side cost $0.020. On the
evening of 10 October the first batch of failure reports reached the tower circle, and nothing came back. The
transcript showed why, and the fix shipped the next day:

- the standard Oracle model spent all its tokens reasoning and wrote nothing; it was given a margin for reasoning,
  and a third change kept that margin from being erased when the same model is registered again later;
- the Oracle had written its orders as the command manual presents them, the verb and then the arguments, and the
  Prince did not read that form; from then on it did, together with JSON inside a code fence;
- from then on the cost of a circle counted the empty attempts, which cost money: before, the
  circle's own line said $0.0091
  and the cost ledger $0.02308.

The new test suite for this fix carries the real block from the transcript: on the old code 10 of its 24 checks fail.
With the fix applied to the live system on 11 October, the test went end to end: the circle answered, and its order
reached the connected system.

Part 4 of the series ["Reviewing the work of AI agents"](https://github.com/zerdastudio/ai-agent-review-case-studies/blob/main/part-4-more-readings-same-rule.md)
re-reads one step of this bridge with twelve short AI reviews, after three rounds of critique.

## How it was built, in numbers

The 947 catalogue entries on Circle Kingdom, from 110 notes:

| what the entry records | entries | notes |
|---|---|---|
| all entries | **947** | **110** |
| work done | 674 | |
| a measurement | 194 | |
| a decision | 70 | |
| other (partial, reverted, no state word) | 9 | |
| mentions an audit or a review | 78 | 33 |
| names an external audit | 55 | 17 |
| mentions a reproduction | 30 | 21 |
| mentions a mutation, a negative proof or a check seen failing | 44 | 30 |
| mentions a new test suite | 62 | 45 |

By month: July 37, August 460, September 70, October 128, November 14; 238 entries come from notes without a date.
681 entries concern Circle Kingdom alone, 266 concern it together with the other parts of the project.

The last five rows are approximate: they are text matches on the entry, so they miss entries worded otherwise and
catch a few that only mention the word. The same fact can also appear in two entries, when two notes record it.

On 7 August, after that day's external audits, the project's offline test suites counted 1,865 checks on 44 suites,
none failing.

## Five things the notes show

**1. A defect is reproduced before it is fixed.** An audit finding is not accepted on its word. On 30 July the
third-round findings on the memory layer (a provider SDK called with its old interface, a wrong attribute, a
dimension mismatch, a test that exited 0 on failure) were each reproduced by running them before any correction.
The same note reads the fourth round as one lesson: the checks had tested each function and not the wiring between
them.

**2. A guard is put where it cannot be bypassed.** The first Guardian checked the turn output at the twelve places
where the formations call a model. An external audit found a thirteenth, the Oracle's opening of the Main circle.
The fix was not a thirteenth call: the check moved into the constructor of the turn object, so every turn passes
through it by construction. The sentence "after every turn", repeated in five documents, had been true for twelve
turns out of thirteen; it became true for all.

**3. Model output is read as hostile.** The Kid guards what enters memory from outside material. Its approval was
read from the first `APPROVED:` anywhere in its answer, so an echo of the material could override it; it is now read
line-anchored, and the minimum wins. A Kid that writes no verdict counts as zero approvals, not one. External
material reaches the model fenced with a random delimiter per request, invisible characters removed, the guard in
the system message and the material in the user message. To harden the reader of the Guardian's `SUBSTANCE:`
marker, 5,880 forms of it were generated and read by the old and the new reader, to see which readings changed.

**4. A measurement replaces a guess.** The recruit circle gave the Elder the raw model catalogue in a
2,000-character slot: the Elder read 25 rows of 411, all from one supplier. After the change it reads 60 rows from
four suppliers, cheapest first, with a header that says how many it sees. The first try at the slot size, 6,000
characters, was chosen on a fake catalogue with short model ids; with realistic ids a check failed, and the size
became 8,000.

**5. Concurrency is closed at the write.** Per-role reference files of a box are set from the terminal and applied
by the running system. Four review rounds in a row found holes: first a cap that skipped its check on the first file,
and blocking file reads on the event loop; then a lost update when two orders arrived before the next loop; then the
same lost update on a single role; then the same on the per-role prompts. The final form: each order carries an
operation (add, remove, set) with a delta of names, and the merge happens inside one atomic job of the executor.
In vector search, a filter applied after the
nearest-neighbour query let discarded rows eat the window: the minimal experiment returned `[]` with the filter
after and `['gold']` with the filter inside the query. The filter moved inside.

## What carries over

This is the one section that draws a conclusion. The connected system was driven through a command table and a
mailbox, and nothing in that design was specific to it.

- **Behaviour as data.** A new reasoning task is a catalogue row, validated when it is built, not a new code path.
- **A manifest and a whitelist.** The connected system published its commands in a table and read a mailbox; a
  circle gave it orders, limited to the commands that circle needed.
- **One definition of empty, one exit point.** A circle with nothing to say stops before spending, and every ending
  is read in one place.
- **Every attempt priced.** Failed and empty calls cost money, so they are counted.
- **Checks seen failing.** In the notes, a new check is made to fail once, on the old code or with the guard turned
  off, before it is trusted.

## How this case was made

The 178 release notes of the project were transcribed into a catalogue twice, independently, by two Claude Code
agents on two different Claude models, following written criteria. Where the two disagreed, the difference was
decided by reading the note, and for the last batch by a written rule. The catalogue has 3,333 entries; each one
says what its note says was done, decided or measured, with the note and the lines it comes from.
947 entries concern Circle Kingdom.

The counts in this case come from one counting program run on that catalogue and on the code. The dated facts
(costs, dates, checks that failed on the old code) are quoted from the notes, each with its note and lines in a source
table. The catalogue and the source table are internal.

## Limits

- **It counts what the notes record.** It does not re-run the work, and outside its last section it does not judge
  it.
- **An entry is a unit of the catalogue, not of effort.** One entry can be a one-line fix or a new module.
- **The text matches are approximate.** The audit, reproduction, mutation and test-suite rows count entries that
  use the matched words.
- **The connected system appears only through its interface:** its mailbox, its command table, its failure reports
  and its activity log.
- **238 entries have no date**, because their notes carry none in the name or in the text.
