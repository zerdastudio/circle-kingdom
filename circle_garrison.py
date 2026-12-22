"""
circle_garrison.py — THE GARRISON: who decides WHEN a PRO circle opens.

✅  INTEGRATED ON 07/08 (DA_FARE §6 part two, §26bis M3-M5).
    ⚠️ Until that day this header said "TODAY THIS FILE HAS NO
    WORK, AND IT IS ON PURPOSE... it gets wired in the day of the Tower circle": it was
    true at the delivery of 05/08 and it stayed on, describing the state
    PRE-INTEGRATION, that is the opposite of what the file does now.
    Finding of an external audit, and it was right — whoever rereads it in a year
    would have fallen for it.

    As it is in this copy: ONE entry of the catalog declares a trigger, the example
    circle `outpost_report` (`trigger_source="pyramid"`, batch 1, cooldown
    300s, max_wait 0), so `Garrison(...).watches()` holds ONE watch.
    The Dragon builds it, once only (`circle_dragon.py`), and
    hands it to the Prince: it is the Prince who calls `signal()` at every watched
    envelope, and `patrol()` in the Dragon's round. The first client was the
    circle `k1_tower` (cooldown 900s), which is not in this copy: the examples
    below talk about it. The arrow is
    always and only toward here — this file knows nobody and calls
    nobody, and its bench measures that on the nodes of the syntax tree.

WHAT IT IS
──────
A PRO circle today opens one-to-one: an envelope arrives, a reunion starts
(`prince.py:277-279`). For `k1_tower` this is not enough — it wants to OPEN EVERY
N ENVELOPES and then KEEP QUIET FOR A WHILE. There are three knobs, and three because
two alone leave open a hole that is only seen by thinking about it:

    batch     how many envelopes pile up before opening   (MINIMUM quantity)
    cooldown  how many seconds of silence after an opening  (MINIMUM interval)
    max_wait  how long before it opens anyway, with the batch not full  (MAXIMUM wait)

⚠️ **`cooldown` does NOT solve starvation, and believing it does is the easy mistake.** The first
two knobs are both MINIMUMS: they say "not before N envelopes" and "not
before T seconds". Neither ever says "open now". So an error
that arrives alone, with `batch=5` and nobody else behind it, stays in the queue for
ever: the circle does not open, the problem is not looked at, and there is no
error anywhere — the system is working exactly as it was
told. `max_wait` is the only UPPER limit of the three, and the only one that
can make an incomplete batch open.

The three compose with no hidden precedence: `batch` OR `max_wait` say
that there is a reason to open, `cooldown` says whether it is too early. The cooldown is never
overridden — if it is longer than `max_wait`, the cooldown rules, and
that is fine: the spending cap is not broken through by a liveness knob.
`max_wait=0` (the default) = off, that is the behavior of before.

⚠️ Without the patrol, `max_wait` would never fire: time passes precisely when
nothing arrives. It is `patrol()` that looks at the clock — see below.

Writing them inside the Prince would mean a counter and a timestamp per
circle inside `relay_inbound`, that is the proliferation of branches that
`CircleSpec` was written to abolish (`circle_pro.py:12-17`). Here thirty
circles with thirty different rhythms are thirty rows of CATALOG and a single
code path.

WHAT IT DOES NOT DO — and these are prohibitions, not omissions
───────────────────────────────────────────
1. IT DOES NOT DISPATCH. It does not decide who may command whom: that stays with
   `box_targets` and `manifest_ref`, which are another gate and stay where they
   are. Neither of the two names appears here, and the bench checks it on the
   source.
2. IT DOES NOT BECOME THE SECOND CONSUMER OF A CHANNEL THAT ALREADY HAS AN OWNER.
   The Garrison WATCHES the channels — Pyramid, mail, box — but they are not all
   watched the same way, and the difference is not one of taste: some are
   CONSUMED by reading them. `CirclePyramid.read_pending` ARCHIVES the envelopes while
   it reads them (`circle_pyramid.py:144`), and the Royal Mail does the same. On those
   channels a second reader does not sit beside the first: it steals its envelopes, and whoever
   loses the race sees nothing — in silence. So there the Garrison is
   FED by whoever already owns the channel: it is the Prince who, after reading,
   calls `signal()`. On a channel that is NOT consumed by reading — the boxes are
   files, looking at them takes them from nobody — the Garrison will be able to look on
   its own, and `signal()` will remain the same entry point. The first client (`k1_tower`)
   comes from the Pyramid, so today it is done this way; the form does not impose it
   tomorrow.
3. IT DOES NOT TRANSLATE AN ENVELOPE INTO A CIRCLE. The table `kind` -> circle belongs to the
   Prince (`prince.py:300-417`) and stays his. Here the circle arrives already
   named: `signal(source, spec_key, payload)`.
4. IT DOES NOT ASSEMBLE THE INPUTS. `Opening.buste` are the raw envelopes, in order of
   arrival. Turning them into the `pro_inputs` of the spec is the work of the circle that
   receives them, and depends on its `InputPart` (`circle_pro.py:348-362`).
5. IT DOES NOT BUILD A `CircleRequest`. It returns an `Opening`, which is data.
   Whoever opens stays the Prince — and the origin stays his too (`origin="prince"`,
   `prince.py:346`): the Garrison says WHEN, not WHO authorizes.

WHERE THE TRIGGER COMES FROM — the decision, and its why
─────────────────────────────────────────────────────────
The channels the Garrison watches are FOUR — see `SORGENTI` below: the
**Pyramid** (the envelopes of ALL the linked kingdoms, not only K1: K1's Tower
arrives from here like any other data of theirs), the **boxes**, **circle_tower** (the
failures of K2), the King's **mail**. The first client, `k1_tower`, lights up
from the Pyramid; others will take the trigger elsewhere. The choice was: wire
in the first client's channel now, or give the channel a NAME from the start.

**The channel is a NAME, and it lives in the catalog entry** — next to formation,
box and manifest, which are already there. Three reasons, in order of weight:

  a) With the Pyramid wired in, the second client is not a row: it is a second
     entry method, a second state, a second pair of knobs. That is
     two branches — and with four channels, four. With the source as a name,
     a new
     circle is ONE catalog row (`trigger_source="box"`) plus the caller
     that signals. Zero branches, always.
  b) Without the name, the state cannot say WHERE what opened a
     circle comes from. With two live channels and one counter, "5 envelopes" does not distinguish
     five Pyramid envelopes from three Pyramid ones and two box ones — and the latter
     should not even be in the same queue.
  c) Without the name, "this watch listens to the boxes" has no place to
     live, so it ends up in the caller: the same double declaration that
     made the Reflection run from the wrong box (`circle_pro.py:148-151`).

What it costs today: a string. It is not a free abstraction — it is the field that
avoids reopening this file at every new channel.

**And the name must be DECLARED.** `SORGENTI` is the list of the channels a
watch may monitor. A name outside that list is a REFUSAL at
construction, not a watch that stays quiet: a typo (`"posta"` for `"mail"`) would not
give an error, it would give a circle that never opens — and nobody would go to
look for the reason in a string. Failing closed is the same choice as the
whitelist of commands (`circle_pro.py:183-186`).

The catalog field does NOT exist yet: it is read with `getattr`, and until
it is there the result is zero watches — which is exactly the intended delivery. The
day it is there, this file does not change. The change to `circle_pro.py` is the
first item of `GARRISON_modifiche_richieste.md`.

THE THREE KNOBS AT WORK — what is not obvious from reading the names
─────────────────────────────────────────────────────────────────
- The cooldown limits the OPENINGS, not the entry of data. During the silence
  the envelopes keep piling up: throwing them away would mean losing K1's telemetry
  with no error, and it is precisely the failure that `CirclePyramid.drop`
  documents having already paid once (49 envelopes out of 50 lost in silence,
  `circle_pyramid.py:88-96`).
- So the queue can exceed `batch` during a long cooldown, and a
  cap is needed — `tetto_buste`. It is not an invented constraint: it is the containment of a
  state on disk that otherwise grows without end. The discarded envelopes are
  COUNTED and logged, never in silence.
- A full batch must not stay still just because no new envelope
  arrives, and a `max_wait` would NEVER fire if only the receiver looked at it —
  time passes precisely when nothing arrives. `signal()` evaluates the
  watch it has just touched; `patrol()` evaluates them all by looking at
  the clock, and must be called from the Dragon's round. For `batch` the patrol is a
  convenience; for `max_wait` it is the only way it has of existing. It is the same
  defect — and the same remedy — as `_maybe_run_muse()` on the empty-queue branch
  (`circle_dragon.py:2085-2089`).
- `max_wait` opens an INCOMPLETE batch, so the circle must be able to run on
  little material. It is not a problem of the watch, but whoever writes the
  spec must be told: asking for `batch=20` and `max_wait=1h` means accepting reunions of
  a single envelope.

WHY IT DOES NOT IMPORT `circle_pro` AT THE TOP
─────────────────────────────────────────
Declared precedent: `prince.py:88-95` does not import `k1_commands` at
module level, because that way `import prince` became fallible every time that
file was not reachable — and it also switched off the methods that did not
need it. Identical here: `circle_pro` imports `circle`, and `import circle_garrison`
must not depend on the health of four thousand lines this file does not touch.
The catalog is resolved lazily, and can be injected — which is also what makes
the bench runnable without the Kingdom.

STATE ON DISK — ONE FILE PER WATCH, and at the declared scale it is not a detail
─────────────────────────────────────────────────────────────────────────────────
Atomic write (tmp + `os.replace`) like Pyramid, RoyalMail and RecruitStaging.
Without persistence, a restart of the Dragon zeroes the accumulation and a `batch=5` never
reaches five under a supervisor that restarts.

But the form matters more than persistence. The first version of this file
kept ONE document with all the watches inside, rewritten whole at every
envelope. With one watch you do not see it; with a hundred and twenty every single envelope of a
kingdom rewrites the accumulated queue of all the other hundred and nineteen — that is, the
cost of an envelope grows with the number of circles of the system, and a peak hour
pays it squared. It is not a premature optimization: it is the failure mode that
shows up exactly when the system starts to serve.

So: **one folder, one file per watch**, key in the file name. It is the
same scheme as `recruit_staging.py:43-63` (one file per kingdom), and it brings with it
three other properties that the single document did not have:
  - two watches never contend for the same write;
  - a corrupt file loses ONE watch, not all (since 20/12 it does not "lose" it: it STOPS it — a
    watch whose file was there and could not be read does not open, does not take in and does not rewrite that
    file until it is repaired or removed; see `_block_by_file`);
  - an orphan watch is simply a file that no `Watch` claims.

`state_dir=None` is allowed and means MEMORY ONLY, with a warning: it is for the
benches, and it is for today, because the persistent path is a variable that
`circle_paths.py` does not have yet. This file does NOT read the environment by itself — the
table of paths is there for that (`circle_paths.py:57-68`), and a fallback
written here would be the eighteenth copy of the defect that module closes.

THE OPENING CONSUMES THE QUEUE
──────────────────────────
When it opens, the envelopes leave the queue and the queue is emptied: the envelope that
triggered the opening does not trigger it again in the next round. What happens afterwards to
that circle — it succeeds, fails, is stopped — is not the Garrison's business. It
opens; the rest of the chain belongs to others.

AN OPENING THAT IS NOT SAVED DOES NOT EXIST (20/12, dafare 273, step 3c)
──────────────────────────────────────────────────────────────────────
Until 20/12 the queue was emptied and the cooldown moved in memory, the save could fail with a
line in the log, and the opening went out all the same: after a restart the old queue and the
old cooldown came back from the disk, and the same circle opened — and was paid — a second
time, inside the cooldown. Now `signal()` and `patrol()` go through `_open_saved()`: if the save
of the emptied queue fails, the envelopes and the timers go back as they were and NOTHING opens;
the next signal or patrol tries again. While the last save of a watch failed, `room()` is 0 for
it. What this does NOT close: an envelope that was queued while the save was failing, and then
a stop — it was in memory only, and it is lost (the log said so when the save failed).
The save of an opening is durable (fsync of the file and of the folder), so this holds for a
stop of the machine too. AFTER the rename the file IS the emptied queue: if the fsync of the
folder then fails, the opening is GIVEN all the same (21/12, review of the 3c code, D4 — taken
back in memory, with a fault that stays the circle never opened and a restart lost its reports:
the disk already said "emptied"). The failure is logged once per watch and shown by `report()`
(`not_durable`); what it leaves open is a stop of the MACHINE before the disk writes the rename
down: the old queue could come back, and its circle open a second time.

A STATE THAT DID NOT LOAD STAYS STILL (20/12, review of the 3c design v5)
────────────────────────────────────────────────────────────────────────
`_load` used to leave a watch whose file it could not read as NEW: no queue, no `last_opened`.
The first signal after such a restart opened a circle seconds after the one before, inside the
cooldown, and the first save wrote over the file, queue and all. Now that watch is still: it
does not open, `room()` is 0, and its file is not written over, until the operator repairs or
removes the file and K2 starts again. If the folder itself cannot be listed, every watch is
still. And a clock that went back no longer removes the last opening: it is brought to now.

DECLARED LIMIT — delivery at most once
──────────────────────────────────────────────
If the Prince dies between `read_pending` (which has already archived the envelope) and
`signal()`, that envelope is lost. It is not a defect introduced here: the
reflection path of today has the same window, between the read and
`session_queue.put`. The Garrison NARROWS it, because it persists every envelope
as soon as it receives it. Closing it altogether means changing the Pyramid (archiving
after the confirmation, not during the read), and it is outside this work:
flagged in `GARRISON_modifiche_richieste.md`, not designed.

THE DECLARED SCALE — twenty kingdoms, 100+ pro circles, four channels
──────────────────────────────────────────────────────────────────
It is not a vague "later": it is the target, and this file is written to
bear it. What changes, concretely:

  - **The watch is per CATALOG KEY**, and the key is global. Twenty
    kingdoms are not twenty Garrisons: they are more entries in the same catalog, and the
    Garrison does not even know that kingdoms exist. One more kingdom does not touch
    this file.
  - **The Pyramid is not a channel, it is a channel per kingdom.** The name of the
    source stays `pyramid`: which kingdom sent the envelope is a DATUM of the
    envelope (`mittente`), not a branch. The Garrison records it and does not
    interpret it; the `Opening` carries it, so whoever opens the circle knows where
    the material comes from. ⚠️ `circle_pyramid.py:46-48` knows today TWO wired
    directions (`k1_to_k2`, `k2_to_k1`): the cap on twenty kingdoms is there, not here —
    see `GARRISON_modifiche_richieste.md`.
  - **A circle can give birth to a circle** (box option). The Garrison does not
    forbid it and does not encourage it: it records the `mittente` even when it is a
    circle, so a ring is readable instead of invisible. ⚠️ It is the only
    channel where the trigger can re-enter itself — a ring A→B→A that
    feeds itself burns real money. This project has already met that failure
    once and closed it by removing the `reflect` command from the
    Reflection (`circle_pro.py:602-605`). Here the only thing that really LIMITS
    a ring is the **cooldown**: it is what puts a cap on the openings per
    unit of time, and for that a watch on `box` with `cooldown=0` gets
    an explicit warning. Not a refusal: a ring is not demonstrated, and the
    project forbids invented constraints (`circle_pro.py:444-449`). But it must not
    pass in silence.
"""
from __future__ import annotations

import json
import logging
import copy
import math
import os
import tempfile
import time
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger("Kingdom2.Garrison")

# ── THE NAMES OF THE CATALOG FIELDS ───────────────────────────────────────────
# Constants and not scattered strings: the field does not exist yet in `CircleSpec`, and
# the day it enters the name must be comparable in one place only — between
# this file and the requested change. A typo between the two would not give an
# error: it would give zero watches, that is a Garrison that stays quiet while seeming on.
CAMPO_SOURCE = "trigger_source"
CAMPO_BATCH = "trigger_batch"
CAMPO_COOLDOWN = "trigger_cooldown"
CAMPO_MAX_WAIT = "trigger_max_wait"

# ── THE CHANNELS A WATCH CAN MONITOR ──────────────────────────────────────────
# The three the Kingdom has today. The table is a HAND-MADE DECLARATION: the
# Garrison cannot verify by itself that somebody signals it something, and it is not
# the one that owns the channels. It serves one thing only, and it is enough — that a
# typo in the name be an error instead of a mute circle.
#
# `si_consuma` is not an implementation detail: it says whether the channel bears a
# second reader. Where reading ARCHIVES, the Garrison must be FED by whoever
# already owns the channel (the Prince for the Pyramid, the Dragon for the mail) —
# see point 2 at the top of the file. Where it is not consumed, one day it will be able to
# look on its own, and `signal()` will remain the same entry point.
#
# A new channel (the Tower, for the `k2_tower` of §17) is ONE row here plus the
# caller that signals. No branch: that was the point of the decision.
_SORGENTI: Dict[str, dict] = {
    "pyramid": {
        "si_consuma": True,   # circle_pyramid.py:144 archivia leggendo
        "padrone": "il Principe, in relay_inbound (prince.py:261)",
        "cos_e": ("le buste dei regni collegati. E' il canale piu' grosso: la "
                  "Torre di K1 arriva DA QUI, non da un canale suo — un regno "
                  "manda i suoi dati alla Piramide e basta."),
        "puo_rientrare": False,
    },
    "box": {
        "si_consuma": False,  # they are files: looking at them takes them from nobody
        "padrone": "nessuno lo svuota leggendolo",
        "cos_e": ("gli output delle box. Alcune box sono collegate ad altre, e "
                  "un cerchio puo' farne nascere un altro passando di qui."),
        # The ONLY channel where what the system produces re-enters as a trigger.
        # See the note on rings at the top of the file: here the cooldown is not a
        # convenience, it is the cap.
        "puo_rientrare": True,
    },
    "circle_tower": {
        "si_consuma": False,  # it is an archive: it is read without consuming it
        "padrone": "nessuno lo svuota leggendolo",
        "cos_e": ("l'archivio dei fallimenti di K2 (circle_tower.py), per i "
                  "cerchi che si riuniscono sui fallimenti nella box kingdom."),
        "puo_rientrare": True,   # a failed circle can trigger the circle on failures
    },
    "mail": {
        "si_consuma": True,   # pending_orders archivia leggendo
        "padrone": "il Drago, nel suo giro (circle_dragon.py:2026-2028)",
        "cos_e": ("la posta privata Re <-> K2: un messaggio che innesca un "
                  "cerchio. Dichiarato, oggi non serve a nessuno."),
        "puo_rientrare": False,
    },
}
# Read-only: a "declarative" table that can be rewritten at runtime is not
# declarative, and a `SORGENTI["qualcosa"] = ...` from another module would let through
# a channel that nobody ever decided. A new channel is added HERE,
# in the source, where it shows in a diff.
SORGENTI = MappingProxyType(_SORGENTI)

# Cap of envelopes per watch. A DECLARED number, not a measured one: it only serves to
# keep the state on disk bounded when a long cooldown holds back many
# envelopes. It is recalibrated the day the real volumes are seen — like `TEMPLE_MAX_CHARS`,
# which DA_FARE §22 keeps fixed for the same reason (the data to choose
# the number is missing). The discard is never silent: it is counted and logged.
TETTO_BUSTE = 200

# Incremented when the SHAPE of the document changes so that the old one is no
# longer readable. `_load` ignores the versions it does not know instead of
# guessing them. A NEW field with a safe default (like `first_ts`) does not
# require the bump: old files do not have it and it falls back.
STATE_VERSION = 1


def _queue_in(doc: dict) -> list:
    """The queue a state file carries: [] if the key is NOT THERE, the list if it is a list.
    ANYTHING ELSE RAISES: `null`, `false`, `0`, a text, a number, an object are not a list of
    envelopes, and the Garrison always writes a list. ONE reading for the three branches of
    _load (round 7, Valkyrie and Freya: `null` passed for «not there» in two of them, and the
    third did not look at the shape at all)."""
    if "queue" not in doc:
        return []
    coda = doc["queue"]
    if not isinstance(coda, list):
        raise ValueError(f"queue is not a list ({type(coda).__name__})")
    return coda


def _moment(doc: dict, campo: str) -> Optional[float]:
    """A time read from a state file: None if the field is absent or null, its float if it is a
    finite number. ANYTHING ELSE RAISES. A `last_opened` that is there and cannot be read is not
    «never opened»: read so, the watch opened inside its cooldown at the first signal (21/12,
    review of the 3c code, D1: a string, a boolean, a list, NaN, -Infinity). In Python True is an
    int: a boolean is refused by name, or `true` would be the first second of 1970."""
    valore = doc.get(campo)
    if valore is None:
        return None
    if isinstance(valore, bool) or not isinstance(valore, (int, float)) or not math.isfinite(valore):
        raise ValueError(f"{campo} is not a finite number ({valore!r})")
    return float(valore)


def _safe_name(chiave: str) -> str:
    """Catalog key -> safe file name. Exact copy of the rule of
    `recruit_staging.py:31-34`: no path separators, no surprises.
    Two keys that sanitize the same are a mute failure — `_load` looks for them and
    says so."""
    base = "".join(c if (c.isalnum() or c in "-_") else "_" for c in (chiave or ""))
    return (base or "senza_nome").lower()


# ── I DUE DATI ────────────────────────────────────────────────────────────────
@dataclass(frozen=True, kw_only=True)
class Watch:
    """A watch: a circle of the catalog, its source, its knobs.

    It is not built by hand in production — `Garrison` derives it from the catalog
    entry. It is built by hand in the benches, and that is intended: it is the only way to
    test the mechanism without the real catalog declaring a trigger.
    """
    spec_key: str
    source: str
    batch: int = 1
    cooldown: float = 0.0
    max_wait: float = 0.0
    box: str = ""

    def __post_init__(self):
        # Validation at CONSTRUCTION, like `CircleSpec.__post_init__`
        # (circle_pro.py:196-201): a wrong watch must fail when the
        # Garrison is built, in one place only, not at the first envelope.
        if not isinstance(self.spec_key, str) or not self.spec_key.strip():
            raise ValueError(f"Watch: 'spec_key' dev'essere una stringa non vuota "
                             f"— ricevuto {self.spec_key!r}.")
        # `box` was the only unvalidated field. In practice `_build_watches` forces it
        # to a string, so from a normal Garrison you never get here —
        # but a field that escapes the common rule is an inconsistency that the
        # next field copies.
        if not isinstance(self.box, str):
            raise ValueError(f"Watch(spec_key={self.spec_key!r}): 'box' dev'essere "
                             f"una stringa — ricevuto {self.box!r}.")
        if self.source not in SORGENTI:
            raise ValueError(
                f"Watch(spec_key={self.spec_key!r}): canale {self.source!r} "
                f"sconosciuto. Dichiarati: {sorted(SORGENTI)}. Un refuso qui "
                f"non darebbe un errore piu' avanti: darebbe un cerchio che "
                f"non si apre mai, e nessuno ne cercherebbe il motivo in una "
                f"stringa. Un canale nuovo si aggiunge a "
                f"circle_garrison.SORGENTI insieme al chiamante che lo segnala.")
        if not isinstance(self.batch, int) or isinstance(self.batch, bool) \
                or self.batch < 1:
            raise ValueError(
                f"Watch(spec_key={self.spec_key!r}): 'batch' dev'essere un "
                f"intero >= 1 — ricevuto {self.batch!r}. `batch=1` significa "
                f"'apri a ogni busta', cioe' il comportamento di oggi.")
        for campo in ("cooldown", "max_wait"):
            val = getattr(self, campo)
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                raise ValueError(
                    f"Watch(spec_key={self.spec_key!r}): {campo!r} dev'essere un "
                    f"numero di secondi — ricevuto {val!r}.")
            if not math.isfinite(val):
                # 21/12, found by the Lab's review: a NaN compares False with everything, so a
                # NaN cooldown passed «< 0» here and was NO cooldown at all in _valuta.
                raise ValueError(
                    f"Watch(spec_key={self.spec_key!r}): {campo!r} must be a finite number of "
                    f"seconds — got {val!r}.")
        if self.max_wait < 0:
            raise ValueError(
                f"Watch(spec_key={self.spec_key!r}): 'max_wait' negativo "
                f"({self.max_wait!r}). 0 = spento, nessuna apertura a batch "
                f"incompleto.")
        # With batch=1 the queue already opens at the first envelope: 'max_wait' can
        # never fire sooner, so it does NOTHING. It is a permission you believe you
        # have given and that did not arrive — the same case for which `commands`
        # without `manifest_ref` raises (circle_pro.py:300-307), and it is treated
        # the same: it is said, not let through.
        if self.max_wait > 0 and self.batch == 1:
            raise ValueError(
                f"Watch(spec_key={self.spec_key!r}): 'max_wait' con 'batch'=1 "
                f"non fa niente — con batch 1 si apre gia' alla prima busta, e "
                f"l'attesa massima non puo' scattare prima. Alza 'batch', "
                f"oppure togli 'max_wait'.")
        if self.cooldown < 0:
            raise ValueError(
                f"Watch(spec_key={self.spec_key!r}): 'cooldown' negativo "
                f"({self.cooldown!r}). 0 = nessun silenzio imposto.")
        # WARNING, not refusal — and the difference is calibrated, not convenient.
        # On a channel where what the system produces can re-enter as a
        # trigger, a ring A->B->A without cooldown opens circles as long as there is
        # budget. The cooldown is the only thing that puts a cap on it. But a
        # ring is not PROVEN in this system, and the project forbids
        # invented constraints (circle_pro.py:444-449): so it is said, loudly, and
        # not prevented.
        if self.cooldown == 0 and SORGENTI[self.source].get("puo_rientrare"):
            logger.warning(
                f"[GARRISON] presidio '{self.spec_key}' su '{self.source}' con "
                f"cooldown=0: su questo canale l'innesco puo' rientrare da un "
                f"cerchio, e senza cooldown un anello non ha nessun tetto. "
                f"Se e' voluto, va scritto nella voce di catalogo.")


@dataclass(frozen=True, kw_only=True)
class Opening:
    """What the Garrison hands over when it decides to open.

    It is DATA, not a session request: no `manifest_ref`, no
    target, no queue. Whoever receives it builds the `CircleRequest` with its
    own rules — which is the border between "when it opens" and "who commands whom".

    ⚠️ `buste` is a tuple of RAW dicts: the container is frozen, the
    content is not. Whoever receives it must not modify them — freezing them for real
    would cost a conversion of every envelope at every opening, and it is not worth a
    theoretical case; but the promise of `frozen=True` is half, and it must be said.
    """
    spec_key: str
    source: str
    box: str
    buste: Tuple[dict, ...]
    motivo: str
    ts: float

    @property
    def payloads(self) -> Tuple[Any, ...]:
        """Only the contents, without the arrival instant — the form needed by
        whoever has to fill the `pro_inputs` of a spec."""
        return tuple(b.get("payload") for b in self.buste)

    @property
    def mittenti(self) -> Tuple[str, ...]:
        """Who sent each envelope, in order, `""` where not declared.

        With twenty kingdoms writing to the same Pyramid, "which kingdom
        does this material come from" is a question the circle will ask — and the
        answer either comes out of here or no longer exists. The Garrison carries it and
        does not read it: none of its decisions depends on the sender.
        """
        return tuple(str(b.get("mittente") or "") for b in self.buste)


# ── THE GARRISON ──────────────────────────────────────────────────────────────
class Garrison:
    """The Prince's garrison over the PRO circles.

        g = Garrison(state_dir="data2/garrison")
        ap = g.signal("pyramid", "k1_tower", payload)   # None = not yet
        for ap in g.patrol():                            # full batches waiting
            ...

    Built ONCE and kept alive: the state in memory and the one on disk
    must have a single owner. Two instances on the same file overwrite
    each other (last writer wins) and lose envelopes.

    ⚠️ ATOMICITY INVARIANT — IT BREAKS WITH AN `async def`
    ---------------------------------------------------------
    `signal()` and `patrol()` are ATOMIC with respect to each other, and not
    because somebody protects them: because they are SYNCHRONOUS and run on the same
    event loop. Between the `coda.append(...)` and the `coda.clear()` inside
    `_valuta()` there is no suspension point, so no other
    coroutine can slip in between. There is no lock because none is
    needed — not because somebody forgot.

    The consequence, which is the reason this line exists: the day
    one of the two methods becomes `async def` (or gains an `await` inside,
    even just to write to disk without blocking the loop), the invariant
    falls in SILENCE. Two concurrent signals could read the
    same queue, both decide to open, and deliver the same envelopes twice
    — or a `patrol()` suspended halfway could empty a queue in
    which a `signal()` has just added an envelope never seen. No bench of
    today would see it: they are all synchronous, like the code they test.

    Whoever makes one of the two methods asynchronous must, in the same round, add
    an `asyncio.Lock` around the queue->decision->emptying section AND the
    bench that tests the concurrency. Finding R4-5 of the external audit, and the
    choice of leaving the write synchronous at every envelope (instead of
    transitions or debounce) is exactly what holds up this
    property: the durability of the envelope and its atomicity are the same
    line of code. The cost of that write is MEASURED, not estimated —
    see block [17] of `test_circle_garrison_guard.py`.
    """

    def __init__(self, catalogo: Optional[Any] = None,
                 state_dir: Optional[str] = None,
                 tetto_buste: int = TETTO_BUSTE,
                 orologio: Optional[Callable[[], float]] = None,
                 monotono: Optional[Callable[[], float]] = None):
        """
        catalogo     dict {key: entry} or a callable that returns it.
                     None = the real catalog, resolved LAZILY (see why at the
                     top of the file). The REAL catalog, if it is unreachable, does not
                     raise: it degrades to zero watches with a warning, like every other
                     component of the Dragon. A catalog PASSED by the caller does not: a
                     callable that raises, raises (it is the caller's code; until
                     21/12 this line promised "does not raise" for both, and
                     the Lab's review read it literally).
        state_dir    the state folder, one file per watch. None =
                     memory only, with a warning.
        tetto_buste  how many envelopes at most are kept per watch.
        orologio     injectable for the benches. Default `time.time` — wall
                     clock and not monotonic, because the cooldown must survive
                     a restart, and `time.monotonic()` starts over.
        monotono     the clock that does not jump (21/12, N2): the cooldown is ALSO counted on
                     it, from the moment this process gave the last opening of a watch.
                     Default `time.monotonic` when the wall clock is the real one. With an
                     injected wall clock and none given here there is NO such count: a bench
                     clock is the only time there is, and a bench that wants it gives both.
        """
        self._catalogo = catalogo
        self._state_dir = state_dir
        self._tetto = max(1, int(tetto_buste))
        self._now = orologio or time.time
        self._mono = monotono or (time.monotonic if orologio is None else None)
        # 21/12 (review of the 3c code, N2). When THIS process gave the last opening of each
        # watch, on the clock that does not jump, read AFTER the save. The wall clock alone let
        # two openings out one second apart: after a jump back and forward, and when the save
        # of the first one stalled (its time is read before the write, it is given after).
        self._given: Dict[str, float] = {}

        self._watches: Dict[str, Watch] = {}
        self._queues: Dict[str, List[dict]] = {}
        self._last: Dict[str, float] = {}
        self._discarded: Dict[str, int] = {}
        self._orphans: Dict[str, dict] = {}
        # the key of an orphan -> the FILE it was read from: the name of a file says nothing of the
        # key inside it (forget() removed the file named after the key, which may be another's)
        self._orphan_files: Dict[str, str] = {}
        self._avvisi: Dict[str, List[str]] = {}
        # Since when there has been unseen material, zeroed at every opening.
        # It is NOT the instant of the oldest envelope in the queue: see _attesa().
        self._primo: Dict[str, float] = {}
        # 20/12 (dafare 273, step 3c). The watches whose LAST save failed: nothing opens from them
        # and nothing more is taken in for them (room() is 0) until a save succeeds.
        self._primo_moved: set = set()                   # watches whose first arrival _attesa corrected or made up
        self._unsaved: set = set()
        # 21/12 (review of the 3c code, D4). The watches whose last DURABLE save was written but
        # the fsync of the folder failed, with the error: the opening was given all the same.
        self._not_durable: Dict[str, str] = {}
        # What _load() found, for whoever must decide on «no queue names this»: such an answer is
        # worth something only if every saved state was read, and read whole.
        #   loaded_whole   False if the state folder is not there or could not be listed, or if a
        #                  file was skipped or loaded by halves (another version, malformed,
        #                  another source, cut at the ceiling, an entry that is not an envelope)
        #   load_problems  one line per such fact, with the name of the file
        #   loaded_files   how many state files were read whole (0: «no saved state found»)
        self.loaded_whole: bool = True
        self.load_problems: List[str] = []
        self.loaded_files: int = 0
        # A WATCH WHOSE SAVED STATE WAS THERE AND DID NOT LOAD is treated as one that cannot be saved
        # (review of the 3c design v5, 20/12): room() is 0, it does not open, and ITS FILE IS NOT
        # WRITTEN OVER — until the operator repairs or removes it; at the start after that it loads.
        # Without this a restart that could not read `last_opened` opened a circle seconds after the
        # one before, inside the cooldown, and the first save threw away the queue the file held.
        # spec_key -> why. `_not_loaded_all` is the same for EVERY watch: the folder itself could
        # not be listed, so no watch knows what it had.
        self._not_loaded: Dict[str, str] = {}
        self._not_loaded_all: str = ""

        if state_dir:
            # Once, here — not at every write. `_save` redid it at every
            # envelope: a syscall per envelope that serves no purpose.
            try:
                os.makedirs(state_dir, exist_ok=True)
            except Exception as e:
                logger.error(f"[GARRISON] cartella di stato non creabile "
                             f"({state_dir}): {e} — l'accumulo restera' in memoria.")
        self._build_watches()
        self._load()

        if state_dir is None:
            logger.warning(
                "[GARRISON] nessuna cartella di stato: l'accumulo vive in "
                "memoria e un riavvio lo azzera. In produzione va passato un "
                "percorso.")
        logger.info(
            f"[GARRISON] pronto — {len(self._watches)} presidio/i "
            f"({', '.join(sorted(self._watches)) or 'nessuno'}), "
            f"stato: {state_dir or 'in memoria'}")

    # ── the catalog -> the watches ───────────────────────────────────────────
    def _voci(self) -> Dict[str, Any]:
        sorgente = self._catalogo
        if sorgente is None:
            try:
                import circle_pro
                return dict(circle_pro.CATALOGO)
            except Exception as e:
                logger.warning(
                    f"[GARRISON] catalogo dei cerchi PRO non raggiungibile ({e}) "
                    f"— nessun presidio. Il Garrison non e' il posto in cui un "
                    f"guasto di circle_pro deve diventare un crash.")
                return {}
        # A catalogue that is GIVEN is the caller's code: a callable that raises, raises (the bench
        # holds it, section [6]). Only the fallback on the TRUE catalogue, above, is fail-soft.
        if callable(sorgente):
            return dict(sorgente())
        return dict(sorgente)

    def _build_watches(self) -> None:
        """A catalog entry becomes a watch ONLY if it declares a source.

        `getattr` and not a direct access: the field does not exist yet in
        `CircleSpec`, and until it does the result must be zero watches
        — not an AttributeError. The day the field enters, this method does not
        change by a line: that is the whole substance of the choice on the source.
        """
        for chiave, voce in self._voci().items():
            source = getattr(voce, CAMPO_SOURCE, None)
            if not source:
                continue
            w = Watch(
                spec_key=str(chiave),
                source=str(source),
                batch=getattr(voce, CAMPO_BATCH, 1),
                cooldown=getattr(voce, CAMPO_COOLDOWN, 0.0),
                max_wait=getattr(voce, CAMPO_MAX_WAIT, 0.0),
                box=str(getattr(voce, "box", "") or ""),
            )
            self._watches[w.spec_key] = w
            self._queues.setdefault(w.spec_key, [])
            self._avvisi[w.spec_key] = self._esamina(w)
            logger.info(
                f"[GARRISON] presidio '{w.spec_key}' — sorgente={w.source} "
                f"batch={w.batch} cooldown={w.cooldown:g}s "
                f"max_wait={w.max_wait:g}s box={w.box or '—'}"
                + (f" ⚠ {'; '.join(self._avvisi[w.spec_key])}"
                   if self._avvisi[w.spec_key] else ""))

        # TWO CHECKS THAT CAN ONLY BE DONE HERE, and they must be done here because
        # elsewhere it would be impossible: `Watch` does not know `tetto_buste` (it is a
        # parameter of the Garrison, not of the catalog entry — two identical watches
        # can live under two different caps, bench and production),
        # and it does not know the OTHER watches.
        self._controlla_tetto()
        self._controlla_collisioni()

    def _esamina(self, w: Watch) -> List[str]:
        """The PERMANENT warnings of a watch, not a log line at startup.

        A warning that appears once at boot is easy to lose precisely
        when it matters — months later, in production, while looking at a circle that
        misbehaves. These stay in `report()` and in `tabella()`: whoever
        inspects the watch sees them again every time.
        """
        fuori = []
        if w.cooldown == 0 and SORGENTI[w.source].get("puo_rientrare"):
            fuori.append(f"anello: cooldown=0 su un canale ({w.source}) in cui "
                         f"l'innesco puo' rientrare da un cerchio")
        if w.batch > self._tetto:
            fuori.append(f"batch {w.batch} > tetto {self._tetto}: 'batch pieno' "
                         f"non scattera' mai, apre solo per attesa")
        return fuori

    def _controlla_tetto(self) -> None:
        """`batch` higher than the cap = the watch NEVER opens.

        It is not improbable, it is impossible: the queue is cut to `tetto`
        before it can reach `batch`, so `len(coda) >= batch` is false
        by construction. It is the same starvation that `max_wait` exists to close,
        reached by a third road — and without a single error anywhere.
        Found by an external review: the bench already built this case
        (batch 100, cap 5) and never asked whether the watch opened.

        Refusal if there is no `max_wait` to act as a fallback line, warning if there is: the same
        double threshold the file already uses between `max_wait` on `batch=1` (refusal,
        provably useless) and `cooldown=0` on a channel that re-enters (warning,
        only suspicion).
        """
        for w in self._watches.values():
            if w.batch <= self._tetto:
                continue
            if w.max_wait <= 0:
                raise ValueError(
                    f"presidio '{w.spec_key}': {CAMPO_BATCH}={w.batch} supera "
                    f"tetto_buste={self._tetto} — la coda viene tagliata prima "
                    f"di raggiungere il batch, e senza {CAMPO_MAX_WAIT} questo "
                    f"presidio non si apre MAI, in silenzio. Alza tetto_buste, "
                    f"abbassa {CAMPO_BATCH}, oppure dichiara {CAMPO_MAX_WAIT}.")
            logger.warning(
                f"[GARRISON] presidio '{w.spec_key}': {CAMPO_BATCH}={w.batch} > "
                f"tetto_buste={self._tetto} — 'batch pieno' non scattera' mai, "
                f"l'apertura dipendera' solo da {CAMPO_MAX_WAIT}.")

    def _controlla_collisioni(self) -> None:
        """Two catalog keys that end up in the same state file.

        It is a property of the CATALOG, not of the disk — so it is checked
        here and not in `_load`, where it used to be: there the check was skipped exactly
        at the first start, that is when the folder does not exist yet, which is
        also the moment when a typo in the catalog is most likely.
        Verified: `K1_Tower` and `k1.tower` produced ONE file, the queue of the
        first vanished, zero warnings.

        And it raises instead of logging: they are envelopes in memory that get lost, not
        a corrupt file to tolerate. A `logger.error` tells of the loss
        AFTER it has happened; here it must not happen.
        """
        per_file = {}
        for chiave in self._watches:
            per_file.setdefault(f"{_safe_name(chiave)}.json", []).append(chiave)
        collisioni = {n: sorted(k) for n, k in per_file.items() if len(k) > 1}
        if collisioni:
            raise ValueError(
                f"due o piu' presidi finirebbero nello stesso file di stato: "
                f"{collisioni}. Le loro code si sovrascriverebbero a vicenda e "
                f"le buste di uno sparirebbero senza un errore. Vanno "
                f"rinominate le chiavi di catalogo.")

    # ── interrogazione ───────────────────────────────────────────────────────
    def watches(self) -> Dict[str, Watch]:
        """The live watches. A copy: nobody modifies them from outside."""
        return dict(self._watches)

    def watched(self, spec_key: str) -> bool:
        """Is there a watch for this circle? The caller asks BEFORE
        signaling: `signal()` on an unwatched circle raises, because it is
        a wiring error and not an operating condition."""
        return spec_key in self._watches

    # ── l'ingresso ───────────────────────────────────────────────────────────
    def signal(self, source: str, spec_key: str, payload: Any = None,
               mittente: str = "") -> Optional[Opening]:
        """An envelope has arrived. Returns the `Opening` if it opens, None if not.

        Raises on an unwatched circle or on a source that is not its own:
        they are wiring typos, and a silent typo here is worth a reunion
        that never opens. Same choice as `circle_paths.circle_path()`, which
        raises on an unknown name instead of returning "" (`circle_paths.py:162-171`).
        """
        w = self._watches.get(spec_key)
        if w is None:
            raise KeyError(
                f"nessun presidio per {spec_key!r}. Presidiati: "
                f"{sorted(self._watches)}. Un cerchio si presidia dichiarando "
                f"{CAMPO_SOURCE!r} nella sua voce di catalogo — non da qui.")
        if source != w.source:
            raise ValueError(
                f"il presidio {spec_key!r} ascolta {w.source!r}, non {source!r}. "
                f"Mescolare due sorgenti nella stessa coda darebbe un cerchio "
                f"aperto su materiale di due mondi diversi.")

        adesso = float(self._now())
        coda = self._queues.setdefault(spec_key, [])
        if not coda:
            self._primo.setdefault(spec_key, adesso)
        # `mittente` is RECORDED and not interpreted: with twenty kingdoms on the
        # same Pyramid, and with circles that give birth to others, "where
        # does this envelope come from" is information that would otherwise be lost — and
        # without which a ring is invisible. It is not a branch: no
        # decision of the Garrison reads it.
        coda.append({"ts": adesso, "source": source, "mittente": mittente,
                     "payload": payload})

        scartate = 0
        while len(coda) > self._tetto:
            coda.pop(0)
            scartate += 1
        if scartate:
            self._discarded[spec_key] = self._discarded.get(spec_key, 0) + scartate
            logger.warning(
                f"[GARRISON] '{spec_key}': tetto di {self._tetto} buste superato, "
                f"{scartate} busta/e piu' vecchia/e scartata/e "
                f"(totale scartate: {self._discarded[spec_key]}). Il cooldown "
                f"trattiene piu' materiale di quanto il tetto ne tenga.")

        return self._open_saved(w, adesso, arrived=True)

    def patrol(self, only: Optional[Any] = None) -> List[Opening]:
        """The patrol round: opens the ready watches that no new envelope has
        touched.

        `only` (20/12, dafare 273): if given, the watches to look at — an
        iterable of catalogue keys. The others are NOT looked at: their queues
        stay as they are, not opened and not consumed. The Garrison still
        knows nobody: whoever calls says which watches are its own. Without
        it every watch is looked at, as before.

        It is needed because a full batch held back by a cooldown would stay still
        until another envelope arrives — and if the source goes quiet, for ever.
        It is the same defect that `circle_dragon.py:2085-2089` describes for the
        Muse ("A full Muse batch must not sit on disk just because no NEW
        session arrives") and the same remedy: it is checked even when empty.

        Scans ALL the watches at every round: O(N) where it could be O(k)
        with a heap ordered by next expiry. At 120 watches for a few rounds
        per second it is microseconds on Python dicts, and a heap would be a
        structure to keep in sync — that is, a source of bugs — to
        gain nothing measurable. A line to reopen at 10,000 watches or with
        a very tight Dragon round, not before.
        """
        adesso = float(self._now())
        # ONE key given as a text is that key, not its letters (round 5): set("k1_tower") is a set
        # of characters, no watch has a one-letter key, and nothing was patrolled, in silence.
        ammessi = None if only is None else {only} if isinstance(only, str) else set(only)
        aperture = []
        for w in list(self._watches.values()):
            if ammessi is not None and w.spec_key not in ammessi:
                continue
            # Only the watch that opened is written, or the one with a failed save to retry. With
            # a hundred and twenty watches and a patrol at every round of the Dragon, saving everything at every
            # pass would be the same cost as the single document, moved by one method.
            ap = self._open_saved(w, adesso)
            if ap is not None:
                aperture.append(ap)
        return aperture

    # ── the decision ─────────────────────────────────────────────────────────
    def _valuta(self, w: Watch, adesso: float) -> Optional[Opening]:
        coda = self._queues.setdefault(w.spec_key, [])
        if not coda:
            return None

        # TWO reasons to open, and they are of a different nature. `batch` is a
        # minimum QUANTITY; `max_wait` is a maximum WAIT — the only upper
        # limit of the three knobs, and the only one that can open an
        # incomplete batch. Without it, an envelope that arrived alone stays in the queue
        # for ever and the system does not complain: it is doing what it was
        # told.
        pieno = len(coda) >= w.batch
        attesa = adesso - self._attesa(w.spec_key, coda, adesso)
        scaduta = w.max_wait > 0 and attesa >= w.max_wait
        if not pieno and not scaduta:
            return None

        ultima = self._last.get(w.spec_key)
        if ultima is not None and ultima > adesso:
            # The clock went backwards (daylight saving time, ntp, restored
            # container). A cooldown computed on a future would never end:
            # it is reset and it is said, instead of staying mute for ever.
            # 20/12 (review of the 3c design v5, T4): the last opening is brought back to NOW,
            # not removed. Removed, the cooldown was ZERO: a clock one second back opened a
            # second circle one second after the first. Brought to now, the cooldown lasts its
            # own length from this moment: not for ever, and not nothing.
            logger.warning(
                f"[GARRISON] '{w.spec_key}': last opening in the future "
                f"({ultima:.0f} > {adesso:.0f}) — the clock went back, "
                f"the cooldown starts again from now.")
            ultima = adesso
            self._last[w.spec_key] = adesso

        # THE COOLDOWN IS NEVER OVERRIDDEN, not even by `max_wait`. If the cooldown is
        # longer than the maximum wait, the cooldown rules: the cap
        # on spending is not broken through by a liveness knob. The consequence must be
        # said because it is not obvious from reading the catalog — a `max_wait=600`
        # under a `cooldown=3600` is worth 3600.
        if ultima is not None and w.cooldown > 0:
            trascorso = adesso - ultima
            if trascorso < w.cooldown:
                logger.debug(
                    f"[GARRISON] '{w.spec_key}': {len(coda)}/{w.batch} buste, "
                    f"motivo d'apertura c'e' ma in cooldown "
                    f"({w.cooldown - trascorso:.0f}s al termine) — le buste "
                    f"restano, l'apertura aspetta.")
                return None
        # AND ON THE CLOCK THAT DOES NOT JUMP (21/12, N2): the cooldown is over when BOTH say
        # so. The wall clock holds across a restart; this one holds inside a process, whatever
        # the wall clock does, and counts from when the opening was GIVEN, not decided.
        dato = self._since_given(w.spec_key)
        if dato is not None and w.cooldown > 0 and dato < w.cooldown:
            logger.debug(
                f"[GARRISON] '{w.spec_key}': in cooldown on the monotonic clock "
                f"({w.cooldown - dato:.0f}s left since the last opening was given).")
            return None

        buste = tuple(coda)
        coda.clear()
        self._primo.pop(w.spec_key, None)     # the stopwatch starts over at the next arrival
        self._last[w.spec_key] = adesso
        perche = (f"batch {w.batch} pieno" if pieno
                  else f"attesa massima {w.max_wait:g}s superata "
                       f"({attesa:.0f}s, batch {len(buste)}/{w.batch})")
        # `ultima is not None` and not `w.cooldown`: at the FIRST opening no
        # cooldown was waited, and writing it all the same was a false reason
        # in a log that exists to explain why a circle opened.
        motivo = (f"{len(buste)} buste da '{w.source}' — {perche}"
                  + (f", dopo {w.cooldown:g}s di cooldown"
                     if (w.cooldown and ultima is not None) else ""))
        # The log line of the opening is written by _open_saved(), once the opening EXISTS.
        return Opening(spec_key=w.spec_key, source=w.source, box=w.box,
                       buste=buste, motivo=motivo, ts=adesso)

    def _since_given(self, spec_key: str) -> Optional[float]:
        """Seconds since this process gave the last opening of the watch, on the clock that does
        not jump. None if it gave none (a restart: the wall clock decides alone), or if there is
        no such clock."""
        if self._mono is None or spec_key not in self._given:
            return None
        return float(self._mono()) - self._given[spec_key]

    def _attesa(self, spec_key: str, coda: List[dict], adesso: float,
                correggi: bool = True) -> float:
        """For how long this watch has had unseen material.

        ⚠️ It is measured from the FIRST arrival after the last opening, not from the
        oldest envelope still in the queue, and the difference is not academic. With the
        latter, a continuous flood that exceeds the cap keeps `max_wait` off
        for ever: the oldest envelope is discarded and REPLACED by one
        just arrived, so the wait never grows. Measured before the
        fix: 600s of flood, 115 envelopes discarded, wait 30s, circle never
        opened — that is, the circle on failures stays closed precisely during
        an incident, which is the moment when it is needed.

        An external review proposed to soften the promise in the docstring.
        They are two separate things, and I accept only one: discarding the OLD ones
        remains right (you lose the old, you keep the recent). But what the
        stopwatch MEASURES is another decision, and measuring the envelope instead
        of the watch was the mistake. This way `max_wait` is a guarantee, not a
        guarantee-except-when-needed.

        `correggi=False` for the readers: `report()` presents itself as an inspection,
        and an inspection that modifies what it inspects is a surprise for whoever
        reads only the signature. The correction belongs to `_valuta`, which is already
        deciding.
        """
        primo = self._primo.get(spec_key)
        if primo is None:
            # State written before `first_ts` existed: it falls back on the
            # oldest envelope, which is the behavior of back then.
            try:
                ts = coda[0].get("ts")
                if isinstance(ts, bool):
                    # In Python True is an int: `true` was the instant 1.0, the year 1970, and
                    # `max_wait` had passed at the first look (round 7). Refused by name, as _moment does.
                    raise ValueError("ts is a boolean")
                primo = float(ts)
                if not math.isfinite(primo):
                    # A NaN is not a time: every comparison with it is False, and `max_wait` never
                    # came (round 6, the Lab's review). Like a `ts` that is not a number: from now.
                    raise ValueError("ts is not a finite number")
            except (TypeError, ValueError, AttributeError, IndexError, OverflowError):   # an integer of 400 digits
                primo = adesso
                if correggi:
                    self._primo_moved.add(spec_key)       # made up here: it must reach the disk
            if correggi:
                self._primo[spec_key] = primo
        if primo > adesso:
            # Clock moved backwards: a negative wait would keep max_wait
            # off for ever, in silence — the failure that max_wait closes,
            # reopened by the protection.
            if correggi:
                logger.warning(
                    f"[GARRISON] '{spec_key}': l'attesa parte da un istante nel "
                    f"futuro ({primo:.0f} > {adesso:.0f}) — orologio spostato "
                    f"indietro. L'attesa riparte da adesso.")
                self._primo[spec_key] = adesso
                self._primo_moved.add(spec_key)           # corrected here: it must reach the disk
            return adesso
        return primo

    # ── ispezione ────────────────────────────────────────────────────────────
    def queued(self) -> Dict[str, Tuple[dict, ...]]:
        """Every envelope this Garrison knows of, by queue: the watched ones AND the orphans (a
        state file whose circle is not watched today: its envelopes are still on disk, and the day
        the watch comes back they are its queue). A PURE READ, and a COPY. For whoever must know
        what a queue may still name before letting something go — together with `loaded_whole`,
        because a state that was not read says nothing about what it holds."""
        # A copy all the way down (21/12): with dict(b) the payload inside was the queue's own.
        out: Dict[str, Tuple[dict, ...]] = {
            chiave: tuple(copy.deepcopy(b) for b in coda) for chiave, coda in self._queues.items()}
        for chiave, doc in self._orphans.items():
            coda = doc.get("queue") if isinstance(doc, dict) else None
            out[chiave] = tuple(copy.deepcopy(b) for b in (coda if isinstance(coda, list) else ())
                                if isinstance(b, dict))
        return out

    def room(self, spec_key: str) -> int:
        """How many more envelopes the queue of one watch takes. A PURE READ. Zero while the last
        save of that watch failed: what cannot be written down is not taken in. Whoever feeds a
        watch asks BEFORE taking an envelope in charge: at the ceiling signal() drops the oldest
        (the belt stays), and a dropped envelope is one somebody had already answered for."""
        if spec_key in self._unsaved or self.not_loaded(spec_key):
            return 0
        return max(0, self._tetto - len(self._queues.get(spec_key, ())))

    def report(self) -> List[dict]:
        """The state of every watch, for an inspection command or a log.

        PURE READ: it touches neither queues, counters, nor the instant of the envelopes.
        """
        adesso = float(self._now())
        righe = []
        for chiave in sorted(self._watches):
            w = self._watches[chiave]
            ultima = self._last.get(chiave)
            resta = 0.0
            if ultima is not None and w.cooldown > 0:
                resta = max(0.0, w.cooldown - (adesso - ultima))
            dato = self._since_given(chiave)
            if dato is not None and w.cooldown > 0:
                resta = max(resta, w.cooldown - dato)    # the same two clocks as _valuta
            coda = self._queues.get(chiave, [])
            in_coda = len(coda)
            attesa = (adesso - self._attesa(chiave, coda, adesso,
                                            correggi=False)) if coda else 0.0
            manca = (max(0.0, w.max_wait - attesa)
                     if (coda and w.max_wait > 0) else None)
            motivo = (None if not coda
                      else "batch" if in_coda >= w.batch
                      else "attesa" if (w.max_wait > 0 and attesa >= w.max_wait)
                      else None)
            righe.append({
                "spec_key": chiave, "source": w.source, "box": w.box,
                "batch": w.batch, "cooldown": w.cooldown, "max_wait": w.max_wait,
                "in_coda": in_coda, "scartate": self._discarded.get(chiave, 0),
                "ultima_apertura": ultima, "cooldown_residuo": resta,
                "attesa": attesa, "attesa_residua": manca,
                "motivo": motivo,
                "avvisi": list(self._avvisi.get(chiave, ())),
                "unsaved": chiave in self._unsaved,
                "not_durable": self._not_durable.get(chiave, ""),
                "not_loaded": self.not_loaded(chiave),
                # a watch whose state did not load does not open: it is never «ready». Nor is one whose
                # last save failed (round 5): its opening is not given until the state is written.
                "pronto": (motivo is not None and resta <= 0.0 and not self.not_loaded(chiave)
                           and chiave not in self._unsaved),
            })
        return righe

    def orphans(self) -> Dict[str, dict]:
        """Envelopes left on disk for circles that today are NOT watched.

        They are not thrown away on their own: somebody accumulated them, and deleting them in
        silence at the first start after a catalog change would be data loss
        disguised as cleanup. They are seen here and removed with `forget()`.
        """
        return {k: copy.deepcopy(v) for k, v in self._orphans.items()}

    def forget(self, spec_key: str) -> int:
        """Throws away the orphan envelopes of a circle, deliberately. Returns how many."""
        orfano = self._orphans.get(spec_key)
        if orfano is None:
            return 0
        # A queue that is not a list holds no envelope (queued() already reads it so): until 21/12
        # len() of it raised here, and the one tool that removes an orphan could not remove that
        # one (found by the Lab's review).
        coda = orfano.get("queue")
        n = sum(1 for b in coda if isinstance(b, dict)) if isinstance(coda, list) else 0   # envelopes, as queued() counts
        # THE FILE THE ORPHAN WAS READ FROM, not the file named after its key (21/12, found by the
        # Lab's review of this code): with a.json carrying key «b» and b.json carrying key «c»,
        # forget("b") removed b.json — the queue of «c», which nobody asked to forget — and left
        # a.json, so «b» came back at the next start.
        nome = self._orphan_files.get(spec_key)
        if self._state_dir and nome:
            try:
                os.unlink(os.path.join(self._state_dir, nome))
            except FileNotFoundError:
                pass                                     # gone already: forgotten all the same
            except OSError as e:
                # NOT forgotten, and said (21/12, found by the Lab's review): the error was
                # swallowed, forget() answered «n thrown away», and the next start had them back.
                logger.error(f"[GARRISON] the orphan '{spec_key}' is NOT thrown away: its file '{nome}' "
                             f"could not be removed ({e}). It would come back at the next start.")
                return 0
        self._orphans.pop(spec_key, None)
        self._orphan_files.pop(spec_key, None)
        logger.info(f"[GARRISON] scartate {n} buste orfane di '{spec_key}'.")
        return n

    def tabella(self) -> str:
        """`chi aspetta cosa` (who waits for what), reading the watches instead of grepping.

        Same reason as `circle_pro.tabella()` (`circle_pro.py:642-647`): with
        more watches alive, "who opens, from which source and at what rhythm"
        must be answerable at a glance.
        """
        righe = ["PRESIDI — cerchio → canale → batch → cooldown → attesa max → in coda",
                 f"{'cerchio':<14} {'canale':<13} {'box':<12} {'batch':>6} "
                 f"{'cooldown':>9} {'attesa':>8} {'in coda':>8}  stato"]
        if not self._watches:
            righe.append("(nessun presidio: nessuna voce di catalogo dichiara "
                         f"{CAMPO_SOURCE!r})")
            return "\n".join(righe)
        for r in self.report():
            if r["pronto"]:
                stato = f"PRONTO ({r['motivo']})"
            elif r["motivo"] is not None:
                stato = f"cooldown {r['cooldown_residuo']:.0f}s"
            else:
                stato = f"accumula {r['in_coda']}/{r['batch']}"
                if r["attesa_residua"] is not None:
                    stato += f", apre fra {r['attesa_residua']:.0f}s"
            if r["scartate"]:
                stato += f" (scartate {r['scartate']})"
            for a in r["avvisi"]:
                stato += f"  ⚠ {a}"
            if r["unsaved"]:
                stato += "  ⚠ STATE NOT SAVED: nothing opens until a save succeeds"
            chiave = r["spec_key"]
            canale = r["source"]
            box = r["box"] or "—"
            att = f"{r['max_wait']:.0f}s" if r["max_wait"] else "—"
            righe.append(
                f"{chiave:<14} {canale:<13} {box:<12} "
                f"{r['batch']:>6} {r['cooldown']:>8.0f}s {att:>8} "
                f"{r['in_coda']:>8}  {stato}")
        return "\n".join(righe)

    # ── state on disk: ONE FOLDER, ONE FILE PER WATCH ────────────────────────
    #
    # The form matters more than persistence. A single document rewritten at every
    # envelope makes each one pay the cost of ALL the watches of the system: with
    # a hundred and twenty circles, an envelope of a kingdom rewrites the accumulated queue of the
    # other hundred and nineteen. Here an envelope touches a single file, always, however
    # the catalog grows. Same scheme as `recruit_staging.py:43-63`.
    def _path(self, spec_key: str) -> str:
        return os.path.join(self._state_dir, f"{_safe_name(spec_key)}.json")

    def _load(self) -> None:
        if not self._state_dir:
            return                                       # memory only: nothing was ever saved
        if not os.path.isdir(self._state_dir):
            # __init__ has just tried to make it: if it is not there now, what it held (if
            # anything) could not be read. Not «nothing saved»: «not known».
            self._not_whole(f"the state folder is not there ({self._state_dir})")
            self._not_loaded_all = f"the state folder is not there ({self._state_dir})"
            return
        try:
            tutti = os.listdir(self._state_dir)
            nomi = sorted(n for n in tutti if n.endswith(".json"))
            # The `.tmp` files are the half-writes of a process that died between `mkstemp` and
            # `os.replace`. Nobody claims them and nobody removed them: on a
            # container that restarts often, the folder fills up with leftovers.
            for n in tutti:
                if n.endswith(".tmp"):
                    try:
                        os.unlink(os.path.join(self._state_dir, n))
                        logger.info(f"[GARRISON] rimosso scarto di scrittura '{n}'.")
                    except OSError:
                        pass
        except Exception as e:
            logger.error(f"[GARRISON] cartella di stato illeggibile "
                         f"({self._state_dir}): {e} — riparto da vuoto.")
            self._not_whole(f"the state folder could not be listed ({type(e).__name__})")
            self._not_loaded_all = (f"the state folder could not be listed ({self._state_dir}: "
                                    f"{type(e).__name__})")
            return

        orfani_file = self._orphan_files             # the key of an orphan -> the file it was read from
        orfani_doppi: set = set()                    # the keys found in more than one file: none is read
        orfani_contati: set = set()                  # the orphans counted in loaded_files (read whole)
        for nome in nomi:
            fp = os.path.join(self._state_dir, nome)
            # The WHOLE body inside the try, and not only the `json.load`. Before, the
            # try closed right after the read, so a VALID JSON file
            # with a wrong type (`discarded: "abc"` — a version rollback,
            # a merge, a bench writing there) made `int()` jump
            # outside the protection: the exception left `_load`, went up to
            # `__init__`, and the Garrison DID NOT START. That is exactly the opposite
            # of the property this scheme promises — "a corrupt file
            # loses ONE watch, not all". Malformed is not only broken
            # JSON: it is also right JSON with the wrong content.
            # (Found by an external review; the bench tested only the first.)
            try:
                with open(fp, encoding="utf-8") as f:
                    doc = json.load(f)
                # The version is the INTEGER the code knows. `true` and `1.0` are equal to 1 in Python
                # and are not it (round 6, the Lab's review: a boolean passed for version 1).
                if (not isinstance(doc, dict) or isinstance(doc.get("version"), bool)
                        or not isinstance(doc.get("version"), int) or doc.get("version") != STATE_VERSION):
                    trovata = doc.get("version") if isinstance(doc, dict) else "?"
                    logger.warning(
                        f"[GARRISON] '{nome}': versione {trovata!r}, attesa "
                        f"{STATE_VERSION} — ignorato, non indovinato.")
                    self._not_whole(f"{nome}: version {trovata!r}, not read")
                    self._block_by_file(nome, f"its state file '{nome}' is of version {trovata!r}")
                    continue

                chiave = doc.get("spec_key")
                if chiave is None:
                    chiave = ""                          # no key at all: an orphan under its file's name
                if not isinstance(chiave, str):          # 0 and False too: `or ""` let them through (round 5)
                    # A key that is not a text is a malformed file, like every other (21/12, found
                    # by the Lab's review): a number was a valid key of a dict, the file became an
                    # orphan under it, and with a second orphan `sorted()` of the keys raised OUT
                    # of this try — the Garrison did not start, and K2 went on with no Garrison:
                    # nothing read, nothing opened, for every link.
                    raise ValueError(f"spec_key is not a text ({chiave!r})")
                w = self._watches.get(chiave)
                if w is None or f"{_safe_name(chiave)}.json" != nome:
                    # 21/12 (review of the 3c code, D2). A watch has ONE state file, the one it
                    # writes: <its key>.json, with its key inside. Whatever is not that —
                    if any(f"{_safe_name(k)}.json" == nome for k in self._watches):
                        # — and has the NAME of a watch that is alive (the key inside is absent,
                        # empty, of another case, of another watch) is not an orphan. Filed as
                        # one, that watch started as new, opened inside its cooldown and wrote
                        # over this very file. It stays still.
                        self._not_whole(f"{nome}: the file of a watch, with spec_key "
                                        f"{doc.get('spec_key')!r}: not read")
                        self._block_by_file(nome, f"its state file '{nome}' carries spec_key "
                                                  f"{doc.get('spec_key')!r}, not its key")
                        continue
                    if w is None:
                        orfano = chiave or nome
                        if orfano in self._orphans or orfano in orfani_doppi:
                            # 21/12 (the twin of D2, on the orphans). ONE key in TWO files that no
                            # watch owns: which of them is its queue is not known. The last one by
                            # name won, both counted as read whole, and the start released the
                            # receipts the other one named. Now neither is read, and it is said.
                            if orfano in self._orphans:
                                del self._orphans[orfano]
                                if orfano in orfani_contati:     # only what WAS counted is taken back: an
                                    orfani_contati.discard(orfano)   # orphan not read whole was never added,
                                    self.loaded_files -= 1           # and the count went to -1 (round 5)
                                orfani_doppi.add(orfano)
                                self._not_whole(f"{orfani_file[orfano]}: the key {orfano!r} is in "
                                                f"'{nome}' too, not read")
                            logger.warning(f"[GARRISON] '{nome}' and '{orfani_file[orfano]}' carry the "
                                           f"same key {orfano!r}, and no watch owns it: neither is read.")
                            self._not_whole(f"{nome}: the key {orfano!r} is in "
                                            f"'{orfani_file[orfano]}' too, not read")
                            continue
                        self._orphans[orfano] = doc
                        orfani_file[orfano] = nome
                        # An orphan is read WHOLE by the same rule as a watch's file (21/12, found
                        # by the Lab's review): queued() drops what is not an envelope, and until
                        # then the start took such a file for read whole and released on it.
                        # Only a queue that is NOT THERE is an empty queue: `null`, `false`, `0`, `""`
                        # are something that is not a list of envelopes (_queue_in).
                        try:
                            grezza = _queue_in(doc)
                        except ValueError:
                            grezza = None
                        if grezza is None or any(not isinstance(b, dict) for b in grezza):
                            self._not_whole(f"{nome}: an orphan whose queue holds what is not an envelope")
                        else:
                            self.loaded_files += 1
                            orfani_contati.add(orfano)
                        continue
                    # — and carries the KEY of a watch that is alive under a name no watch owns
                    # (a copy left in the folder by hand) is not read: loaded after the true
                    # file, it put back an old queue and an old cooldown. Not removed, and said.
                    logger.warning(f"[GARRISON] '{nome}' carries the key of watch '{chiave}' but is "
                                   f"not its file ({_safe_name(chiave)}.json): not read.")
                    self._not_whole(f"{nome}: the key of watch '{chiave}' under another name, not read")
                    continue
                # If the catalog changed channel, the old envelopes come from
                # another world: they are thrown away, and it is said. Keeping them would mean
                # opening the first circle of the new channel on material of the
                # old one — an error that would give no signal.
                if doc.get("source") and doc["source"] != w.source:
                    # The same reading of the shape as below (a queue that is not a list raises: the
                    # watch stays still), and ONE number for the log and for the count: the
                    # envelopes, as queued() counts them (round 7: the log said every entry).
                    buttate = sum(1 for b in _queue_in(doc) if isinstance(b, dict))
                    logger.warning(
                        f"[GARRISON] '{chiave}': lo stato porta buste da "
                        f"{doc['source']!r} ma il presidio ora ascolta "
                        f"{w.source!r} — {buttate} "
                        f"busta/e scartata/e.")
                    self._not_whole(f"{nome}: envelopes of another source, dropped")
                    # The envelopes are of another world and go; the COOLDOWN is not: it bounds
                    # what the circle spends, whatever feeds it.
                    ultima = _moment(doc, "last_opened")
                    if ultima is not None:
                        self._last[chiave] = ultima
                    # `first_ts` is not used here (it is the age of envelopes that go), but it is
                    # CHECKED like in the other branch: a time that is there and is not a finite
                    # number raises, and the watch stays still. Until 21/12 only `last_opened` was
                    # read in this branch, so the rule held in one of the two (the Lab's review).
                    _moment(doc, "first_ts")
                    # WHAT GOES HERE IS DROPPED, SO IT IS COUNTED, on top of the total the file carries
                    # — as the other branch does with what the ceiling cuts. (Round 6, the Lab's
                    # review: this branch kept neither, `scartate` said 0, and the first save wrote
                    # «0 dropped» over the file.)
                    self._discarded[chiave] = int(doc.get("discarded") or 0) + buttate
                    continue
                # Only a queue that is NOT THERE is an empty queue, here as in the orphans' branch above.
                # `null`, `false`, `0`, `""`, a text, a number, an object are not a list of envelopes:
                # the file is malformed and its watch stays still (_queue_in raises). (Round 6, the
                # Lab's review: the round-5 cure was written in the orphans' branch only, and `or []`
                # here still read them as empty — the load was «whole», and the start released the
                # receipts that queue may have named. Round 7: `null` was still «not there».)
                grezza = _queue_in(doc)
                coda = [b for b in grezza if isinstance(b, dict)]
                self._queues[chiave] = coda[-self._tetto:]
                if len(coda) != len(grezza) or len(coda) > self._tetto:
                    self._not_whole(f"{nome}: {len(grezza)} entries in the queue, "
                                    f"{len(self._queues[chiave])} loaded")
                # A time that is there and is not a finite number RAISES (_moment), and the
                # watch stays still like for every malformed file — as `discarded` below does.
                ultima = _moment(doc, "last_opened")
                if ultima is not None:
                    self._last[chiave] = ultima
                primo = _moment(doc, "first_ts")
                if primo is not None:
                    self._primo[chiave] = primo
                self._discarded[chiave] = int(doc.get("discarded") or 0)
                # WHAT THE CEILING CUTS AT LOAD IS DROPPED, SO IT IS COUNTED AND SAID, like every
                # envelope that is dropped. Until 21/12 a saved queue longer than the ceiling lost
                # its oldest envelopes here with no count and no line in the log, and the first
                # save wrote the file over (found by the Lab's review).
                tagliate = len(coda) - len(self._queues[chiave])
                if tagliate > 0:
                    self._discarded[chiave] += tagliate
                    logger.warning(f"[GARRISON] '{chiave}': the saved queue held {len(coda)} envelopes and "
                                   f"the ceiling is {self._tetto}: the {tagliate} oldest dropped at load "
                                   f"({self._discarded[chiave]} dropped in all).")
                self.loaded_files += 1
            except Exception as e:
                # The watch is reset whole: a half-loaded state
                # would be worse than an empty one, because it would look good. And the
                # key is taken from the FILE NAME, not from `doc`: if the
                # `json.load` blew up, `doc` does not exist at all.
                mezzo = nome[:-5]
                for chi in list(self._watches):
                    if _safe_name(chi) == mezzo:
                        for d in (self._queues, self._last,
                                  self._primo, self._discarded):
                            d.pop(chi, None)
                logger.error(
                    f"[GARRISON] state file '{nome}' unreadable or malformed: {e} — "
                    f"its watch stays STILL; the other watches go on.")
                self._not_whole(f"{nome}: unreadable or malformed ({type(e).__name__})")
                self._block_by_file(nome, f"its state file '{nome}' is unreadable or malformed "
                                          f"({type(e).__name__})")
                continue

        if self._orphans:
            logger.warning(
                f"[GARRISON] buste sul disco per cerchi non presidiati: "
                f"{sorted(self._orphans)}. Non si aprono e non si buttano da "
                f"sole — vedi orphans()/forget().")

    def _not_whole(self, why: str) -> None:
        self.loaded_whole = False
        self.load_problems.append(why)

    def _block_by_file(self, nome: str, why: str) -> None:
        """The watch a state file belongs to, by the NAME of the file (what is inside was not read,
        or is not to be trusted): it stays still until the file is repaired or removed."""
        for chiave in self._watches:
            if f"{_safe_name(chiave)}.json" == nome:
                self._not_loaded[chiave] = why
                logger.error(f"[GARRISON] '{chiave}': {why} — the watch does not open, takes nothing in "
                             f"and does not write over that file, until it is repaired or removed "
                             f"and K2 is started again.")

    def not_loaded(self, spec_key: str) -> str:
        """Why the saved state of this watch did not load, or ''. A PURE READ."""
        return self._not_loaded_all or self._not_loaded.get(spec_key, "")

    def _save(self, spec_key: str, durable: bool = False) -> bool:
        """The file of ONE watch. Atomic write, and NEVER an exception towards
        the caller.

        A failure in recording the accumulation must not make the reading of
        a channel fail — same fail-soft as `CirclePyramid.drop` and
        `CircleTower.report_failure`. But it is not silent: it is logged as
        an error, because from that moment that accumulation lives only in memory.

        Returns True if the state is on disk (or there is no disk to write to: memory only),
        False if the write failed. The failure is logged ONCE per watch, until a save succeeds:
        the patrol tries again at every round of the Dragon.
        """
        if not self._state_dir:
            return True
        w = self._watches.get(spec_key)
        if w is None:
            return True
        if self.not_loaded(spec_key):
            # Never over a file that was not read. Said once, like every save that fails.
            if spec_key not in self._unsaved:
                logger.error(
                    f"[GARRISON] state of '{spec_key}' NOT saved: {self.not_loaded(spec_key)} — "
                    f"what arrives stays in memory only, and a restart loses it.")
            self._unsaved.add(spec_key)
            return False
        doc = {
            "version": STATE_VERSION,
            "spec_key": spec_key,
            "source": w.source,
            "ts": float(self._now()),
            "queue": self._queues.get(spec_key, []),
            "last_opened": self._last.get(spec_key),
            "first_ts": self._primo.get(spec_key),
            "discarded": self._discarded.get(spec_key, 0),
        }
        try:
            fd, tmp = tempfile.mkstemp(dir=self._state_dir, suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(doc, f, ensure_ascii=False)
                    if durable:
                        f.flush()
                        os.fsync(f.fileno())
                os.replace(tmp, self._path(spec_key))
            except Exception:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
        except Exception as e:
            if spec_key not in self._unsaved:            # said once, until a save succeeds
                logger.error(
                    f"[GARRISON] state of '{spec_key}' NOT saved: {e} — "
                    f"the queue goes on in memory only, and a restart loses it.")
            self._unsaved.add(spec_key)
            return False
        self._unsaved.discard(spec_key)
        if durable:
            # AFTER the rename: the file IS the new state, so the save is done and whoever asked
            # is told so. The fsync of the folder only makes the rename survive a stop of the
            # machine: if it fails the state is saved, not durable — said once per watch.
            try:
                cartella = os.open(self._state_dir, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(cartella)
                finally:
                    os.close(cartella)
            except Exception as e:
                if spec_key not in self._not_durable:
                    logger.error(
                        f"[GARRISON] state of '{spec_key}' saved, but the fsync of its folder "
                        f"failed: {e} — the opening is given; a stop of the machine before the "
                        f"disk writes the rename down could bring the old queue back.")
                self._not_durable[spec_key] = f"{type(e).__name__}: {e}"
            else:
                self._not_durable.pop(spec_key, None)
        return True

    def _open_saved(self, w: Watch, adesso: float, arrived: bool = False) -> Optional[Opening]:
        """An opening exists only if its emptied queue AND its new cooldown are on disk. If the
        save fails, the envelopes and the timers go back as they were and nothing opens: the next
        signal or patrol tries again. A circle that is paid is a circle whose opening a restart
        cannot repeat."""
        if self.not_loaded(w.spec_key):
            if arrived:
                self._save(w.spec_key)                   # refused there, and said once: the envelope is in memory only
            return None                                  # it does not open, and its file is not written over
        coda = self._queues.setdefault(w.spec_key, [])
        prima = (list(coda), w.spec_key in self._primo, self._primo.get(w.spec_key),
                 w.spec_key in self._last, self._last.get(w.spec_key))
        apertura = self._valuta(w, adesso)
        # T4 moved the last opening (the clock went back): THAT is written down too (21/12, found by
        # the Lab's review). Kept in memory only, every restart read the time in the future again
        # and started the cooldown again: with restarts closer than the cooldown, never an opening.
        # ... and so is the first arrival, when the same clock moved it (round 5): it is what `max_wait`
        # is measured from, and kept in memory only it was in the future again at every restart.
        # ... also when the file had NO first arrival (a state written before `first_ts` existed) and
        # it was corrected, or made up, from the oldest envelope (round 6, the Lab's review: the round-5
        # cure looked only at a first arrival that was already there). ONE sign for both, set where
        # the first arrival is moved (_attesa): two guards on one thing leave one of them unwatched.
        mosso = (self._last.get(w.spec_key) != prima[4]
                 or w.spec_key in self._primo_moved)
        self._primo_moved.discard(w.spec_key)
        if apertura is None and not arrived and not mosso and w.spec_key not in self._unsaved:
            return None                                  # nothing changed: nothing to write
        # THE SAVE OF AN OPENING IS DURABLE (fsync of the file and of the folder): it is the one
        # write whose loss would repeat a paid circle — after a stop of the MACHINE, not only of
        # the process, the emptied queue and the new cooldown must be what the disk holds. The
        # save of an envelope that only waits is not: one fsync per envelope would be the cost
        # of the whole channel, for a loss the log already declares.
        salvato = self._save(w.spec_key, durable=apertura is not None)
        if apertura is None:
            return None
        if salvato:
            if self._mono is not None:
                self._given[w.spec_key] = float(self._mono())    # read AFTER the save: when it is given
            logger.info(f"[GARRISON] apertura '{w.spec_key}' — {apertura.motivo}")
            return apertura
        coda[:] = prima[0]
        for registro, cera, valore in ((self._primo, prima[1], prima[2]), (self._last, prima[3], prima[4])):
            if cera:
                registro[w.spec_key] = valore
            else:
                registro.pop(w.spec_key, None)
        return None
