"""
palace_paths.py — the Palace's paths, declared ONCE only.

THE PROBLEM THIS CLOSES
----------------------
The same variable had different fallbacks depending on who was reading it:

    PRINCESS_DROP_DIR       pet.py 'data/princess/drop'   royalguard.py '/data/princess/drop'
    PRINCESS_INCOMING_DIR   pet.py 'data/princess/incoming'   royalguard.py 'princess_incoming'
    PRINCESS_AUDIT_LOG      pet.py 'data/princess/audit.jsonl'   royalguard.py 'princess_audit.jsonl'
    PRINCESS_JOURNAL        preflight.py 'data/princess/journal.txt'   royalguard.py 'princess_journal.txt'
                            (retired on 2026-08-02, see the end)

Look at the first one: the LEADING SLASH. At startup pet.py creates `./data/princess/drop`
under the Kingdom root; RoyalGuard then reads `/data/princess/drop`, that is, the
root of the filesystem, which does not exist in the container and is not writable.

Today it does not blow up only because .env.princess declares all four
variables, so the fallback is never used. They are time bombs: they go off
the day a line of that file disappears, or a process starts without dotenv
(a test, a script, a cron). And they go off in SILENCE — two different files,
no error, the audit ending up in one place and whoever looks for it looking
in the other.

Aligning them by hand would recreate the problem the first time someone changes just one.
So they live here, and whoever needs one calls palace_path().

WHY A MODULE OF ITS OWN AND NOT kingdom_manifest.py
------------------------------------------------
The manifest talks about commands and kingdoms; these are paths on disk for the
Palace, a different thing. But above all: this table is also read by
preflight.py, which runs BEFORE everything else inside the container. A
startup check must import as little as possible — a module of 60
lines with no dependencies cannot fail because of a broken command set.

It is also the reason why preflight.py now builds its table FROM
HERE instead of keeping a copy: before, it validated one value and the code used
another, which is the worst way to have a check — it says green about a
thing nobody will use.
"""
from __future__ import annotations

import os
from typing import Dict, Tuple

# var -> (fallback, "file"|"dir", what it is for)
#
# The fallbacks are RELATIVE on purpose: they resolve under the Kingdom root,
# which is the container's WORKDIR and the folder you launch from by hand. They
# are fallbacks, not configuration: the real configuration lives in .env.princess and
# in the compose file, in absolute paths. But when the fallback is used it must at least
# land INSIDE the mounted volume — none of the four above did.
PALACE_PATHS: Dict[str, Tuple[str, str, str]] = {
    "PRINCESS_DROP_DIR":     ("data/princess/drop",         "dir",  "cartella di consegna del cliente"),
    "PRINCESS_INCOMING_DIR": ("data/princess/incoming",     "dir",  "in arrivo"),
    "PRINCESS_AUDIT_LOG":    ("data/princess/audit.jsonl",  "file", "audit di ogni intent eseguito"),
    # NOTE — the fallback was `pet_store.db`, bare, that is, the Kingdom root.
    # preflight.py declared the same value AND THEN would have rejected it: the
    # root is NOT among the persistent roots of the princess role (those are
    # data/princess, data/mail, data2/kingdom2_mail), so with PET_STORE_DB not
    # set the container would have refused to start, citing its own
    # default. Moved under data/princess, where the real value already is
    # in .env.princess. The DB holds REF_REGISTRY (TTL 4h) and
    # TRACE_RETRIES (TTL 1h): if someone ran without the variable, the old
    # file stays where it is and a new one is born — they are two expiring tables,
    # not memory to be preserved.
    "PET_STORE_DB":          ("data/princess/pet_store.db", "file", "stato del Pet"),
    "PRINCESS_ALCH_DB":      ("data/princess/alchemist.db", "file", "Alchimista del Palazzo"),
    # RECRUIT_DIR retired on 2026-09-02 (item 127), see the end.
}


def palace_path(var: str) -> str:
    """The value from the environment if there is one, otherwise the fallback declared above.

    Raises on an unknown variable instead of returning "": a typo in the
    name would surface right away, not in the form of a file written to a
    random folder."""
    try:
        default = PALACE_PATHS[var][0]
    except KeyError:
        raise KeyError(
            f"{var!r} non e' un percorso del Palazzo. Quelli dichiarati sono: "
            f"{', '.join(sorted(PALACE_PATHS))}. Se ne serve uno nuovo, si "
            f"aggiunge QUI — cosi' lo vedono insieme il codice e preflight.py."
        ) from None
    value = os.environ.get(var)
    if value is None:
        return default
    # The NARROWED cut of circle_path (03/08, external review): an
    # inline comment is always preceded by a space (`/x/y # catalogo`), a
    # `#` inside a name is not (`/data/box#1`). The old `split("#", 1)`
    # cut everywhere and turned the second case into a different folder,
    # without an error. This function is the SINGLE source of the Palace's
    # paths — the same reason the twin was narrowed —
    # so the defect applied to all six. A value that starts with
    # `#` is an entire comment: empty -> fallback. test_palace_paths §5bis
    # tests the three tables on the same inputs.
    if value.lstrip().startswith("#"):
        value = ""
    else:
        import re as _re
        value = _re.split(r"\s#", value, maxsplit=1)[0]
    value = value.strip().strip('"').strip("'")
    return value or default


def ensure_palace_dirs() -> list:
    """Creates the declared folders (and the parent folders of the files). Returns
    the list of what it created or found, in order, so startup can
    print it if needed. It does not raise on a single folder: a path that cannot
    be created will be reported by preflight, with the full reason."""
    import pathlib
    touched = []
    for var, (_, kind, _what) in PALACE_PATHS.items():
        p = pathlib.Path(palace_path(var))
        target = p if kind == "dir" else p.parent
        try:
            target.mkdir(parents=True, exist_ok=True)
            touched.append(str(target))
        except Exception:
            pass
    return touched


# ── RETIRED: PRINCESS_JOURNAL (2026-08-02) ───────────────────────────────────
# It was the Princess's local diary, written ONLY by RoyalGuard._write_note,
# reachable ONLY from IntentKind.WRITE_NOTE — which Pet never produced. A
# file that nobody could write and nobody read.
#
# Removed on an explicit decision: the Kingdom's Journal has grown and already
# covers that role, so a second diary in the Palace only added one more place
# to look. With it went away _write_note, the dispatch branch and
# IntentKind.WRITE_NOTE in the two talismans.
#
# If one day the Palace should have a diary of its own again — for example to
# trace the orders it generates by itself once Pet is active — start over
# from here: one line in PALACE_PATHS, and preflight validates it on its own.


# ── RETIRED: RECRUIT_DIR (2026-09-02, item 127) ──────────────────────────────
# It was the recruit catalog, "sender side": the folder where the Princess
# kept the models that the Recruiter had found.
#
# Removed because item 114 (28/08) moved the recruit to K2: the catalog is
# written and read by `recruit_catalog_store` under K2, and the Palace has
# nothing left to put there. Three files already treated it as removed and said so in
# comments — princess_alchemist.py:110, docker-compose.yml:185,
# royalguard.py:614 — while this table kept it alive.
#
# ⚠️ THE POINT, which is the reason the item stayed open for two days:
# it was not enough to delete the folder from disk. `ensure_palace_dirs()` does mkdir
# on EVERY `dir` entry of this table, and `pet.py:506` calls it at startup:
# as long as the line was here, the folder came back empty at the Pet's first start.
# The registry wins over the disk — you remove the line, not the folder.
#
# Also retired from `.env.princess`. `preflight.py` builds its table from
# HERE (:91), so it stops demanding it on its own; a RECRUIT_DIR line left
# in an .env is not a failure, it is just a line nobody reads any more —
# `verify_docker_setup.sh:185` still has one, together with the one for
# PRINCESS_JOURNAL retired on 02/08, and neither of the two breaks anything.
#
# If one day the Palace should have a catalog of its own again, start over from here:
# one line in PALACE_PATHS, and preflight validates it on its own.
