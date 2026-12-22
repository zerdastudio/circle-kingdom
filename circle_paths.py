"""
circle_paths.py — the paths of K2, declared ONLY once.

THE PROBLEM IT CLOSES
----------------------
The exact same defect that `palace_paths.py` closed for the Palace, and
that the round of 02/08 closed for `CIRCLE_KINGDOM_DB`: the fallback written in
several places instead of one. Counted line by line on 03/08:

    KINGDOM2_TOWER_DIR    circle_tower.py:57 · circle_dragon.py:442 · circle_king.py:271
    CIRCLE_ALCH_DB        circle_dragon.py:327 **and** :438 · circle_king.py:264 · circle_monk.py:25
    KINGDOM_EXCHANGE_DIR  circle_dragon.py:105 · circle_king.py:272 (removed on 31/10, with the bridge)
    CIRCLE_TRANSCRIPT_DIR circle_dragon.py:108 · circle_king.py:270
    TEMPLE_ROOT           temple.py:58 · circle.py:665 · circle_king.py:952
    HERMIT_QUEUE          hermit.py:25 · hermit.py:75 · circle_dragon.py:80

None of these is an ACTIVE failure today: `.env.k2` declares all the
variables, so the fallback never comes into play. They are time bombs,
with the same fuse described in `palace_paths.py`: they go off the day a
line of that file disappears, or a process starts without dotenv (a bench, a
script, a cron). And they go off in SILENCE — two different files, no error.

Two details the list does not show, and they were the nasty part:

  - Two classes inherited the Tower's fallback WITHOUT redeclaring it, calling
    `CircleTower()` with no arguments — the Dragon and the Prince. Whoever changed the
    value in the "visible" places would not touch them.
  - `circle_tower.py:57` read the environment at IMPORT-TIME (`_TOWER_DIR =
    os.getenv(...)`), the other two at call time. If the environment changes between
    import and use, the two values diverge. That is the reason why `test_k2.py`
    must keep `_isolate()` before any import of a `circle_*` module.
    With `circle_path()` the read is always at call time, and the problem no
    longer arises, by construction.

AND A PARALLEL LIST INSIDE THE CHECK
------------------------------------------
`preflight.py` kept for the `k2` role a hand-made copy of 13 rows, while for
the `princess` role it built the table from `palace_paths.PALACE_PATHS`. The
comment next to that choice already says why, and it holds identically here:
"it used to validate one value and the code used another, which is the worst way
to have a check — it says green about something nobody will use".

AND IN THE BENCHES, WHERE IT WAS ALREADY DERIVED
-------------------------------------
`test_k2.py:_isolate()` redirects a list of variables into temp, and its
docstring said that "the list is the inventory of preflight.py for the k2 role".
It was not: it was a hand-made copy, and it was missing **REAPER_STATUS_FILE**. It covered
13 persistent out of 13 but 3 volatile out of 4. Identical hole in `test_k1.py`. Neither
of the two instantiated the Reaper, so it did not bite — but the fallback is
`/dev/shm/kingdom2_reaper_status.json`, a shared file: the first bench that
touches the Reaper writes into the production state.

They were the sixteenth and the seventeenth copy of the same inventory, and they were
already divergent. That is why below there is `isolation_map()`: a bench does not
rewrite the list, it asks for it.

WHY A MODULE OF ITS OWN, WITH NO DEPENDENCIES
----------------------------------------
Same reason as `palace_paths.py`: this table is read by `preflight.py`, which
runs BEFORE everything else inside the container. A pre-start check must
be able to import as little as possible — a module with no dependencies cannot fail
because of a broken `circle_*` module. Hence the rule: **this file imports
nothing of the project.**

NOTE ON METHOD, from the previous round: `preflight.py` is invoked by absolute
path, so `sys.path[0]` is its folder and not the CWD. Outside the
container `PYTHONPATH` is needed on the root (in the compose the `test:` service provides it).
It holds identically for this file.
"""
from __future__ import annotations

import os
from typing import Dict, Tuple

# var -> (fallback, "file"|"dir", what it is for)
#
# The fallbacks are RELATIVE on purpose, as in the Palace: they resolve under the
# root of the Kingdom, which is the container's WORKDIR and the folder you launch from
# by hand. They are fallbacks, not configuration — the real configuration lives in
# `.env.k2` and in the compose, in absolute paths.
#
# `data2/` and not `data/`: `bootstrap.sh` declares `data2` as K2's own tree,
# and `circle_dragon.py:951` promises that tree merged. The two historical exceptions
# are declared line by line below.
CIRCLE_PATHS: Dict[str, Tuple[str, str, str]] = {
    "CIRCLE_KINGDOM_DB":     ("data2/circle_kingdom.db",   "file", "Monaco di K2: reunion, box, grade"),
    "CIRCLE_MEMORY_DB":      ("data2/memory2.db",          "file", "memoria vettoriale"),
    "CIRCLE_TRACE_DB":       ("data2/trace2.db",           "file", "Scholar di K2"),
    # ELDER_WISDOM_DB lives in `elder/` and NOT in `data2/`: it is a tree of its own,
    # shared per project and not per kingdom, and it has been so since before the
    # data/data2 split. It is not an oversight to be fixed along with the
    # others — whoever moves it moves the Elder's wisdom, not a K2 file.
    "ELDER_WISDOM_DB":       ("elder/elder_wisdom.db",     "file", "saggezza dell'Elder"),
    "CIRCLE_ALCH_DB":        ("data2/circle_alchemist.db", "file", "Alchimista di K2: costo e affidabilita'"),
    # RENAMED ON 03/08 (DA_FARE §26), all three: they were KINGDOM_MEMORY_DB,
    # KINGDOM_TRACE_DB and KINGDOM_MAIL_DIR, that is NAMES SHARED WITH K1 with
    # divergent fallbacks. The two DBs in K1 fell back on /tmp: if `.env.k1` did not
    # load, K1's memory and traces ended up there and vanished on restart —
    # without an error. The mail was separated by VALUE, entrusted to a comment
    # in `.env.k2` ("must be DIFFERENT from the one in .env.k1") and to the Pet at
    # runtime. Now the collision is impossible by CONSTRUCTION, as already for
    # CIRCLE_KINGDOM_DB on 02/08. The fallback moves to `data2/`: it was the last
    # K2 path that lived under `data/`.
    "CIRCLE_MAIL_DIR":       ("data2/kingdom2_mail",       "dir",  "posta Re <-> K2 (privata)"),
    # 03/08 — the fallback was `circle_tower`, under the root and NOT inside the
    # persistent roots of the compose (`data:data2:elder`, since 31/10 without `circle_pyramid`):
    # if the env did not load, the Tower ended up outside the volumes and vanished with the
    # container. A pre-existing defect, inherited from the three places that
    # declared it — but this table preaches "K2 lives under data2/", and
    # an undeclared exception inside the single source is worse than elsewhere.
    # Aligned with `.env.k2:145`, which already said data2/circle_tower.
    "KINGDOM2_TOWER_DIR":    ("data2/circle_tower",        "dir",  "Torre di K2"),
    "CIRCLE_TRANSCRIPT_DIR": ("data2/museboxes",           "dir",  "transcript delle sessioni"),
    "TEMPLE_ROOT":           ("data2/museboxes",           "dir",  "file delle box (Tempio)"),
    "HERMIT_QUEUE":          ("data2/hermit_queue",        "dir",  "coda dell'Eremita"),
    "RECRUIT_STAGING_DIR":   ("data2/recruit_staging",     "dir",  "dati recruit per regno"),
    "RECRUIT_CATALOG_DIR":   ("data2/recruit_catalog",     "dir",  "catalogo modelli (2 copie)"),
    # 11/08 (audit blocks 1-3) — without this key the Inspector runs without
    # `state_path`: novita()/risolti() stay [] forever, not only on the
    # first round. A file, not a folder: a single state for the only
    # caller in the process (the recruit circle).
    # 30/08 (item 118, closing) — THE ROUND'S HANDLES, frozen at opening.
    # ⚖️ Why a file and not memory: between `recruit_open` and `recruit_close`
    # there is a whole reunion, hence two different processes. And why it is needed:
    # `M01` is not a model, it is a POSITION on an ordered list
    # (`inspector.py:1258`), so a single new model that came into service
    # in the meantime shifts ALL the handles from there on. Measured: opening
    # `M01=deepseek-v4-pro`, closing `M01=deepseek-chat`. Without this snapshot the
    # closing would resolve on a model different from the one the figure
    # chose — and none of the six refusals of `resolve_orders` would
    # notice, because `M01` still very much exists afterwards.
    # ⚠ 01/09 — this comment is the SAME prose as `k2_faq.md:755`, copied
    # from one file to the other. On 31/08 only one of them was updated (external
    # audit, finding 7): two copies of the same sentence are two places where
    # a number can go stale in silence — rule 10.
    "RECRUIT_HANDLES_DIR":   ("data2/recruit_handles",     "dir",  "maniglie del giro, per la chiusura"),
    "RECRUIT_INSPECTOR_STATE": ("data2/recruit_inspector.json", "file",
                                "stato fra i giri dell'Inspector — senza, il delta è vuoto"),
    # 07/08 (M3) — IT IS A FOLDER, NOT A FILE, and the difference is scale:
    # a single document rewritten at every envelope makes each one pay the cost
    # of ALL the garrisons (with 120 circles, one kingdom's envelope rewrites the
    # accumulated queue of the other 119). One file per garrison is the same
    # scheme as `recruit_staging.py:43-63`, and brings three more
    # properties: two garrisons never contend for a write, one
    # corrupted file loses one garrison and not all, an orphan is just a file that
    # nobody claims.
    #
    # Without this row the Garrison runs with `state_dir=None`, that is IN
    # MEMORY: every restart of the Dragon wipes the accumulation, and under the Reaper —
    # which restarts — a cooldown would never finish expiring. The fallback is not
    # inside `circle_garrison.py` on purpose: it would be the eighteenth
    # copy of the exact defect this table was written to
    # close (see the list at the top of the file), and that is why the Garrison does NOT
    # read the environment — its bench checks it.
    "CIRCLE_GARRISON_STATE": ("data2/garrison",            "dir",  "stato dei presidi: un file per cerchio presidiato"),
    # 20/12 (dafare 273, review of step 3a, D1-D4) — THE ROOT OF THE LINKS' MAILBOXES.
    # K2 writes the orders for a linked program in <this root>/<link name>/ and nowhere else
    # (circle_links.py, rule 3; prince._write_order). It is a row of this table, and not a path
    # each link configures, for one reason: "an order never lands in a kingdom's mailbox" cannot
    # be held by a list of forbidden places — in its own container K2 does not know where K1's
    # mailbox is — but it can be held by ONE allowed place, under K2's own tree. Under `data2/`
    # like every other row, and outside CIRCLE_MAIL_DIR: a root that contains K2's own mailbox,
    # or is inside it, turns every link off.
    "CIRCLE_LINKS_MAIL_ROOT": ("data2/circle_links_mail",  "dir",  "mailboxes of the linked programs, one per link"),
}

# The VOLATILE state files are the declared exception: they must be ephemeral
# (/dev/shm so as not to wear out the SSD) and reset at every start by construction —
# the Reaper deletes the old alarm before summoning the Dragon, otherwise it would
# kill it at boot. They are kept separate because `preflight.py` treats them
# differently: for them it only checks that the folder is writable, not that they fall
# under a persistent root.
#
# All four NAMES are shared with K1; it is the values that diverge, and
# all four carry the "2" in the file name — see the note on
# WITCH_STATE_FILE, which until 03/08 was the exception, by mistake.
def _shm(nome: str) -> str:
    """/dev/shm if it is there, /tmp otherwise — the same choice that was made by hand by
    `circle_reaper.py` (four times) and `circle_witch.py` (two). Resolved
    at import and not at call time: /dev/shm does not appear in the middle of a round, and
    `preflight.py` needs a value to print in its table."""
    return f"/dev/shm/{nome}" if os.path.isdir("/dev/shm") else f"/tmp/{nome}"


CIRCLE_VOLATILE: Dict[str, Tuple[str, str, str]] = {
    "KINGDOM_HEARTBEAT_FILE": (_shm("kingdom2_heartbeat"),          "file", "battito del Drago di K2"),
    "KINGDOM_ALARM_FILE":     (_shm("kingdom2_alarm.json"),         "file", "allarme letto dal Reaper"),
    "REAPER_STATUS_FILE":     (_shm("kingdom2_reaper_status.json"), "file", "stato del Reaper di K2"),
    # FIXED ON 03/08, and it was a real bug, found by the guard the day it was
    # extended to K2. `preflight.py` declared "witch_cb_state.json" —
    # WITHOUT the 2, i.e. the file of K1's Witch — while `circle_witch.py` and
    # `circle_reaper.py` both use "witch2_cb_state.json". The pre-start check
    # therefore validated a path that nobody would ever have written, and
    # on top of that of another Kingdom: it is literally "it says green about something
    # nobody will use", the sentence with which the comment on princess in preflight.py
    # explains why parallel lists are the worst way to check.
    "WITCH_STATE_FILE":       (_shm("witch2_cb_state.json"),        "file", "breaker della Strega di K2"),
}

# The one thing a reader must be able to ask for without knowing in which of the two
# dictionaries a variable lives.
_ALL: Dict[str, Tuple[str, str, str]] = {**CIRCLE_PATHS, **CIRCLE_VOLATILE}


def circle_path(var: str) -> str:
    """The value of the environment if there is one, otherwise the fallback declared above.

    Raises on an unknown variable instead of returning "": a typo in the
    name would surface at once, not in the form of a file written in a
    random folder.

    The read is ALWAYS at call time, never at import-time: it is what makes
    the divergence that `circle_tower.py:57` had impossible."""
    try:
        default = _ALL[var][0]
    except KeyError:
        raise KeyError(
            f"{var!r} non e' un percorso di K2. Quelli dichiarati sono: "
            f"{', '.join(sorted(_ALL))}. Se ne serve uno nuovo, si aggiunge "
            f"QUI — cosi' lo vedono insieme il codice, preflight.py e i banchi."
        ) from None
    value = os.environ.get(var)
    if value is None:
        return default
    # Strip the inline comment and the spaces. (03/08, final audit: `_e()` in
    # circle_dragon.py and `clean()` in preflight.py — which this line cited
    # as naive cuts with a small radius — were NARROWED too,
    # together with the other six readers: the sentence below stays as the story
    # of why this is the right cut.) `TEMPLE_ROOT=/x/y  # box` must not become
    # a folder `/x/y  # box`.
    #
    # 03/08, NARROWED after an external review. Those two cut on the
    # FIRST `#`, wherever it is — and as long as they were a handful of scattered reads the
    # radius was small. This function is the SINGLE source of all the paths
    # of K2, so the defect applied to all seventeen: a legitimate path
    # like `/data/box#1` became `/data/box`, that is another
    # folder, without an error.
    #
    # An inline comment is always preceded by a space (`/x/y # box`); a `#`
    # inside a name is not (`/data/box#1`). Cutting only in the first case keeps
    # the intended behavior and removes the defect. A value that starts with
    # `#` remains an entire comment, therefore empty -> fallback.
    if value.lstrip().startswith("#"):
        value = ""
    else:
        import re as _re
        value = _re.split(r"\s#", value, maxsplit=1)[0]
    value = value.strip().strip('"').strip("'")
    return value or default


def ensure_circle_dirs() -> Tuple[list, list]:
    """Creates the declared folders (and the parent folders of the files).

    Returns `(fatte, fallite)`. The failed ones are `(variabile, percorso, errore)`.

    03/08, THE SIGNATURE WAS CHANGED after an external review. It used to return a
    single list, called "what it created or found", and swallowed the
    exceptions with an `except: pass`. That is, a folder that could not be created vanished
    from the list without being distinguishable from one never attempted, and a caller who
    trusted the return value could not know that something had been missed:
    the signature promised an inventory and delivered a silently partial list.
    "preflight will say so" holds at container start, not for a public
    function that anyone can call.

    It still does NOT raise: creating what can be created and reporting the rest is
    the right behavior for a start: a missing permission on a secondary
    folder must not prevent preparing the other twelve.

    The volatile ones are EXCLUDED on purpose: /dev/shm already exists, and creating inside it
    at start is exactly the opposite of "ephemeral"."""
    import pathlib
    fatte, fallite = [], []
    for var, (_, kind, _what) in CIRCLE_PATHS.items():
        p = pathlib.Path(circle_path(var))
        target = p if kind == "dir" else p.parent
        try:
            target.mkdir(parents=True, exist_ok=True)
            fatte.append(str(target))
        except Exception as e:
            fallite.append((var, str(target), f"{type(e).__name__}: {e}"))
    return fatte, fallite


def isolation_map(root: str) -> Dict[str, str]:
    """Every write destination of K2, moved under `root`.

    For the benches. It exists because `test_k2.py` kept this list by hand
    saying it had taken it from preflight, and it was missing REAPER_STATUS_FILE — a
    bench that believes it is isolated and is not entirely so is worse than one that
    is not at all, because nobody rechecks.

    The file name under `root` is the BASENAME of the fallback, not the whole
    path: `data2/circle_kingdom.db` becomes `<root>/circle_kingdom.db`, not
    `<root>/data2/circle_kingdom.db`. The two variables that share the same
    fallback (CIRCLE_TRANSCRIPT_DIR and TEMPLE_ROOT, both `data2/museboxes`)
    therefore keep pointing to the same place inside the temp too — which is
    the true relationship between the two, and a bench that broke it would test a
    configuration that does not exist in production."""
    return {var: os.path.join(root, os.path.basename(default.rstrip("/")))
            for var, (default, _kind, _what) in _ALL.items()}


def preflight_rows() -> list:
    """The table in the form that `preflight.py` expects:
    (variable, fallback, "file"|"dir", what it is for).

    It exists for the same reason the `princess` role does not keep a copy
    of its own: the check must validate the SAME values the code will use."""
    return [(var, default, kind, what)
            for var, (default, kind, what) in CIRCLE_PATHS.items()]
