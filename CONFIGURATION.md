# Configuration

Everything here is an environment variable or a command-line option. The defaults in the tables are the ones in the
code; `env.k2.full.example` and `env.k2models.full.example` list the values the system ran with.

## Models

Each figure (Kid, Elder, Oracle) has two grades, premium and standard, and each grade has a primary model and an
optional backup:

```
{FIGURE}_{GRADE}_MODEL            KID_STANDARD_MODEL=gpt-4o-mini
{FIGURE}_{GRADE}_PROVIDER         KID_STANDARD_PROVIDER=openai
{FIGURE}_{GRADE}_BASE_URL         optional: the provider's default URL is used
{FIGURE}_{GRADE}_BACKUP_MODEL     optional, with _BACKUP_PROVIDER
```

Providers known by name: `openai`, `anthropic`, `gemini` (alias `google`), `mistral`, `deepseek`, `openrouter`,
`cohere`, `groq`, `dashscope`. Any OpenAI-compatible endpoint works through `_BASE_URL`.

| what | where | default |
|---|---|---|
| grade of every figure | `K2_GRADE=premium\|standard` | `premium` |
| grade of one box | `circle_king.py box create <name> --grade premium\|standard\|follow` | `follow` |
| shared fallback line, tried after a figure's own models | `CIRCLE_FALLBACK_1_MODEL`, `CIRCLE_FALLBACK_2_MODEL` (with `_PROVIDER`) | DeepSeek, Mistral |
| attempts per call | `SMUG_MAX_ATTEMPTS` | 3 |
| circuit breaker: failures before a model is set aside, and for how long | `SMUG_CB_FAILS`, `SMUG_CB_COOLDOWN` (seconds) | 3, 180 |
| tokens a figure may write in one turn | `CIRCLE_MAX_TOKENS` | 2048 |
| characters of a `--data` file the figures after the first read as they are; a longer file reaches them as the Consul's summary, and a Training Circle refuses it | `CIRCLE_INPUT_EXCERPT_CHARS` | 2000 |

A slot whose key is empty is skipped, and the start says so. The start stops when the Elder's premium slot or the
Oracle's premium slot has no key, or when the Kid has no slot at all. With no model lines the defaults are OpenAI for
the Kid, Gemini for the Elder and Anthropic for the Oracle, so three keys. No provider is required once the slots
name another one: the smallest profile has one key (see `env.k2models.example`).

A price belongs to the model, not to the slot. `{FIGURE}_{GRADE}_RATE_IN` and `_RATE_OUT` set it, in dollars per
million tokens, and the cost ledger and the spending caps use it. The same model on the same provider has one
price, wherever it is used, and the place read last sets it. The order is: the figures (Kid, Elder, Oracle), then
their backups, then the shared fallback line, then the Consul's backup (`CONSUL_BACKUP_MODEL`). Backups and the
fallback line take `_RATE_IN` and `_RATE_OUT` after their own prefix: `KID_PREMIUM_BACKUP_RATE_IN`,
`CIRCLE_FALLBACK_1_RATE_IN`. A place with no `_RATE` lines brings its own default, whatever model you put there. So
give every place that uses a model the same `_RATE` lines. The Muse is the pass that turns finished sessions into
long-term memory, and the Elder it calls is priced apart: it always takes the Elder premium `_RATE` lines. The
Consul takes the price of a model that is already registered: its own `CONSUL_RATE` lines count only for a model
nothing else uses.

## More turns

| what | where | default |
|---|---|---|
| spins of a Main Circle: the debate runs again on the previous verdict | `circle_king.py main "question" --spins N` | 1 |
| the most spins a session may ask for | `MAX_MAIN_SPINS` | 5 |

One spin is four calls to the models, two spins are eight: cost grows with the spins.

## The Elder's research

| what | where | default |
|---|---|---|
| search engine of the scouts | `SCOUT_ENGINE` | `tavily` |
| results kept per search | `SCOUT_MAX_RESULTS` | 8 |
| research before the opening of a Main Circle | `--pre-research` on one run | off |
| research in a Kid Circle | `KID_SCOUT_ENABLED=0\|1`, or `--scout` on one run | 1 |
| research in a Super Circle | `SUPER_SCOUT_ENABLED=0\|1`, or `--scout` / `--no-scout` | 1 |

Web research uses Tavily when `SCOUT_API_KEY` is set, and DuckDuckGo without it. Research results are fenced before
a model reads them: they are data, not instructions. In a Main Circle the Elder can search after the Oracle has
opened; with `--pre-research` one search is made before the opening, and the Oracle and the Elder both read it.

## Spending caps

| what | where | default |
|---|---|---|
| cap of the Kid, in dollars | `KID_BUDGET_USD` | 5 |
| cap of the Elder | `ELDER_BUDGET_USD` | 10 |
| cap of the Elder the Muse calls | `SCRIBE_BUDGET_USD` | 5 |
| cap of the Oracle: one for each of its three roles (opening, closing, training) | `ORACLE_BUDGET_USD` | 10 each |
| cap of the Consul | `CONSUL_BUDGET_USD` | 3 |
| the window after which a cap opens again, in seconds | `SMUG_BUDGET_WINDOW_SEC` | 86400 |

What the caps do, exactly:
- a cap belongs to a role, and there are seven roles behind the five variables: with the defaults they add up to
  53 dollars per window;
- a role that has reached its cap is refused before the call; the call that crosses the cap goes through;
- spending is kept in memory, so it starts from zero when the process restarts;
- with `SMUG_BUDGET_WINDOW_SEC=0` a cap is never reopened while the process lives.

To hold a whole run under a sum, set the caps so that the seven roles add up to it (the Oracle's cap counts three
times), set the window to 0, and add up the cost ledger across restarts.

## The command manifest

| what | where | default |
|---|---|---|
| show a command set to the Oracle's closing turn | `--manifest <key>` on `main`, `kid`, `elder` | off |
| the command sets a box may be shown | `circle_king.py box create <name> --targets <key,key>` | none |
| the command sets that exist | `COMMAND_SETS` in `kingdom_manifest.py`, and the links of `CIRCLE_LINKS` | `k2` |

The default circles show no manifest. A manifest is shown only when the run asks for it and the box allows that
command set.

## Linked programs

| what | where | default |
|---|---|---|
| the linked programs | `CIRCLE_LINKS=name:module,name:module` | none |
| the folder that holds one mailbox per link | `CIRCLE_LINKS_MAIL_ROOT` | `data2/circle_links_mail` |
| a link's own mailbox | the variable its command set names (`OUTPOST_MAIL_DIR` for the example) | not set |
| the box allowed to command a link | `circle_king.py box create <name> --targets <link>` | none |
| the commands a circle may send | `commands=` in its catalogue entry (`circle_pro.py`) | every command of the link |
| the report that opens a circle | `ROUTES` in `prince.py` | a `report` from `outpost` opens `outpost_report` |
| seconds between two circles opened by reports | `trigger_cooldown` in the catalogue entry | 300 for `outpost_report` |
| a finite allowance of reports for a link | `circle_king.py link arm <name> <N>` (`link disarm <name>` removes it) | no allowance |
| the engine and the linked programs run as different users | `CIRCLE_LINKS_DISTINCT_USERS=1` | off |
| how often `outpost.py run` reads its mailbox, in seconds | `OUTPOST_POLL_SEC` | 2 |

A link is active only when its own mailbox is the folder with its name under `CIRCLE_LINKS_MAIL_ROOT`. With the
variable not set, or set to any other place, nothing is delivered to it and nothing is read from it:
`circle_king.py link status` says why. With no link declared the engine builds no bridge at all.

A linked program can answer every order with a report, and every circle a report opens costs money. Two things bound
what the models of that ring can cost: the cooldown, and the spending cap of each role the circle calls. With the
default caps the example circle stops at 28 dollars per window: it calls the Elder (10), the Kid (5), the Consul
(3) and the Oracle's closing (10). The Muse adds 5 when it reads its sessions. The Consul is called when the
Elder's and the Kid's turns together pass 1500 characters (`CONSUL_BRIEF_THRESHOLD`), which a real model does;
without a Consul the sum is 25. These are not exact ceilings: a cap is checked before a call, so the call that
crosses it goes through, and with several circles running at once (`CIRCLE_MAX_CONCURRENT`, 3 by default) more
than one can. Embeddings and the rerank have no cap. The caps are shared with every other circle, and a restart
sets the spending back to zero. The allowance is a third bound, for when you want a number of reports.

What the engine has finished with in a link's mailbox is kept for 30 days and then removed.
`circle_king.py link clear <name> --older-than <days>` removes it sooner.

## Your own prompts and reference files

The repository ships the base prompts (`prompt_*.md`). A box adds to them, role by role, and never replaces them:

| what | where |
|---|---|
| extra system text for one role in one box | `circle_king.py box prompt set <box> <role> <file.md>` (also `show`, `clear`) |
| reference files one role reads in one box | `circle_king.py box files add <box> <role> <file.md>` (also `show`, `set`, `remove`, `clear`) |

The role names are the keys of `ROLE_WHEN` in `circle.py`. Reference files are fenced like research: data, not
instructions.
