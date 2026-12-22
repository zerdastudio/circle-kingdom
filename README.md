# Circle Kingdom

A reasoning engine — a research project.

By Daniel Accatino · Zerda Studio

Three model roles examine a question in turns, and one of them decides. The **Oracle** opens with a position. The
**Elder** brings what the system remembers about the subject, and can research it. The **Kid** attacks what is on the
table. The Oracle closes with a verdict. A fifth role, the **Consul**, never judges: it summarizes long material
for the figures that read it after the first, and writes the brief of the debate the Oracle closes on. Finished
sessions feed a long-term memory: the **Muse** reads the transcripts in batches and keeps what is worth
remembering.

It is written in Python and runs as one long-lived process that reads its orders from a mailbox folder. A circle
can also send orders to another program, and a report that program leaves can open a circle.

## Try it without keys

```bash
pip install -r requirements.txt
python examples/demo.py
```

The example runs the real engine with a stand-in model: no keys, no network. It prints the four turns of a Main
Circle, then the same question with two spins, then what the memory gives the Elder before its turn, then the
command manifest as the Oracle's closing turn sees it. The last part is the bridge: a circle closes with three
orders for a linked program, two arrive in its mailbox and the other one is refused. The first four parts write
nothing to disk; the last one works in a temporary folder and removes it.

The offline tests are plain scripts; each one exits non-zero if a check fails:

```bash
for t in test_*.py; do
  case "$t" in test_k2.py|test_reale_embedding.py) continue;; esac
  python "$t" > /dev/null || echo "FAILED: $t"
done
```

There are 35 offline tests. Two more, `test_k2.py` and `test_reale_embedding.py`, are live tests: they call the
providers with your keys and cost money. Some of the offline tests need a second system to measure against, for
example to prove that an order is never delivered to one: `fixture_neighbour.py` rebuilds a small one inside the
test process.

## Run it with your keys

```bash
cp env.k2.example .env.k2                 # put your keys here
cp env.k2models.example .env.k2models     # the one-key profile: every figure on OpenAI
python circle_reaper.py                   # the supervisor: starts the engine and restarts it if it stops
```

In another terminal:

```bash
python circle_king.py main "Should we sell to end users or to agencies?"
python circle_king.py inbox
```

`inbox` shows what the engine wrote back: when the circle is over it says so, with its cost. The verdict and every
turn are in the transcript of the session, a JSON file under `data2/museboxes/<box>/sessions/` (the box is `default`
unless you name one with `--context`).

A Main Circle judges a question; it does not look anything up before the Oracle takes a position. For a question
of facts, give it the facts. `python circle_king.py elder "<question>" --data <file>` opens on a document, and
`python circle_king.py main "<question>" --pre-research` makes one web search before the Oracle opens.

In an Elder Circle the Elder reads the whole file. The Kid and the Oracle read it whole when it is no longer than
`CIRCLE_INPUT_EXCERPT_CHARS` (2000 characters unless you change it); a longer file reaches them as a summary written
by the Consul (or, if that fails, as a declared cut), and they are told which of the two they read. Raise the
number when they have to check the document itself.

`python circle_king.py list` shows every command. [CONFIGURATION.md](CONFIGURATION.md) has the options in one place:
models and grades, spins, research, spending caps, the manifest.

This repository was cut from the full system on 22 December 2026. The example and the offline tests run on the
cut. The live runs were made on the system it was cut from, with a multi-provider profile like the one in
`env.k2models.full.example`. On 22 December 2026 a Main Circle with `--pre-research` took a little over two minutes
and cost $0.02 at the standard grade and $0.14 at the premium grade, and an Elder Circle on a document of 17,700
characters took a little over four minutes and cost $0.03. On 31 July 2026 a full test round (a Main Circle, a
Training Circle and a Muse pass) cost about $0.05. Two things have not been run live yet: the one-key profile, which
builds offline, and the bridge in the form it has here, which has run with stand-in models only.

## What is in it

- **Five formations.** Main (Oracle, Elder, Kid, Oracle), Kid, Elder, Training and Super: the same figures in a
  different order, for a different job.
- **Circles as data.** A custom circle is one entry in a catalogue (`circle_pro.py`): formation, box, what each role
  is given to read, and which commands it may be shown. One code path runs them all.
- **Boxes.** A box is an isolated working context with its own memory, its own prompt additions and reference files
  per role, and its own policy: budget, grade, research, which command sets it may be shown.
- **Memory.** Vector memory in SQLite (`elder_memory.py`), fed by the Muse (`muse.py`): add, update or merge by
  distance, every vector stamped with the model that made it, a superseded pattern marked and kept for the audit
  trail.
- **Routing.** One router for every model call (`circle_smuggler.py`): a chain per role, premium and standard
  grades, rate limits, circuit breakers, spending caps, and a ledger of every attempt (`circle_alchemist.py`).
- **Guards.** Research and reference files are fenced before a model reads them (`circle_hound.py`); an empty turn
  stops the circle before the turns after it are paid for (`guardian.py`); every session ends through one exit
  that archives failures (`notary.py`, `circle_tower.py`).
- **A command manifest.** A circle can be shown the commands of another program, and a whitelist says which ones
  (`kingdom_manifest.py`, `lawyer.py`).
- **A bridge to other programs.** A linked program has a command set and a mailbox folder. A circle of the
  catalogue can close with orders for it, and the Prince (`prince.py`) writes them in its mailbox. A report the
  program leaves can open a circle. `outpost.py` is a small linked program to try it with.

## Linking a program

A link is a program outside Circle Kingdom that a circle may send orders to, and that may leave reports for a
circle. Nothing is linked by default. Three things are switched on by hand, and nothing is delivered until all
three are. Two lines in `.env.k2`:

```bash
# the link: its name, and the module that holds its command set
CIRCLE_LINKS=outpost:outpost_commands
# its mailbox, which must be the folder with its name under CIRCLE_LINKS_MAIL_ROOT
OUTPOST_MAIL_DIR=data2/circle_links_mail/outpost
```

And a box that is allowed to command it:

```bash
python circle_king.py box create outpost --targets outpost
python circle_king.py link status
```

`link status` says whether each link is active, and why when it is not. The engine creates the box the next time
it reads its mailbox, about a second later. Then, with the engine running:

```bash
export OUTPOST_MAIL_DIR=data2/circle_links_mail/outpost
python outpost.py send report report.txt
python outpost.py once
```

Outpost does not read `.env.k2`: the `export` tells it where its mailbox is. `send report` leaves a report for
Circle Kingdom, and the report opens the circle `outpost_report`. `once` makes Outpost record the orders that
circle sent it: run it once the circle has closed, because before that it finds nothing. What the bridge
guarantees:

- **Four checks before an order is written.** The session comes from a circle of the catalogue whose closing turn
  was really shown that link's commands. The link is active. The box still has the link among its targets when the
  order leaves. The command is on the circle's whitelist, and the link's command set accepts it.
- **A refusal is archived, with its reason** (`python circle_king.py tower`), and it does not stop the commands
  after it. Only the orders cross: the text of the verdict stays in Circle Kingdom.
- **A report carries data and never chooses the circle.** A table in `prince.py` says which report opens which
  circle, and it has one row, the example's.
- **Reports cannot open circles without limit.** A circle that reports can open has a cooldown, 300 seconds for
  the example, and every figure has a spending cap. `python circle_king.py link arm outpost 20` adds a third limit:
  after 20 reports the link is not read until it is armed again. The reports left in the meantime stay in its
  mailbox, and are read then.
- **The other end is never Circle Kingdom itself.** The name `k2` is reserved and cannot be a link.

The bridge needs a POSIX system: it walks to a mailbox one folder at a time, by descriptor, and refuses symbolic
links. It has run on Linux.

To link a program of your own, write its command set on the model of `outpost_commands.py` and add a circle to
the catalogue on the model of `outpost_report` in `circle_pro.py`. If its reports should open that circle, add a
row to `ROUTES` in `prince.py`. [CONFIGURATION.md](CONFIGURATION.md) lists the options.

## What this version does not do

- **The layer that speaks with people is not here.** The commands still carry their descriptions for it.
- **The circles that worked on the production system's data are not here.** The catalogue keeps two: the model
  review (`recruit`) and the example of a linked program (`outpost_report`).
- **It links programs, not copies of itself.** Until 31 October 2026 the bridge connected this engine to the
  production system, and the case study below tells of an order that crossed it. That end is not in this
  repository.
- **The comments of the test files, some log messages and parts of the command-line output are in Italian.** The
  names in the code are the system's own.

## Where two of its layers went

The memory layer and the routing layer of this system are published as standalone libraries, rewritten to stand on
their own, each with its own test suite:

- [vector-memory](https://github.com/zerdastudio/vector-memory), from `elder_memory.py` and `muse.py`;
- [llm-router](https://github.com/zerdastudio/llm-router), from `circle_smuggler.py`.

Circle Kingdom runs its own originals: it does not import the two packages.

## More

- [Case study](case-study.md): Circle Kingdom read from its own release notes.
- [The system behind the work](https://github.com/zerdastudio/zerdastudio/blob/main/the-system-behind-the-work.md):
  what this engine is part of.

## License

MIT
