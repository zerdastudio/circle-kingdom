"""
circle_pro.py — THE CUSTOM CIRCLES ("PRO"), as DATA.

Why this file exists
──────────────────────────
A pro circle is the SAME debate as a default one: same turns, same
fence, same Consul brief, same manifest gates, same memory,
same transcript. What makes it its own is four things, and they are all
DATA: in which box it lives, which target it commands, which figures have an
extra voice, and which data each one sees.

Writing thirty methods in circle.py would mean copying thirty times the
discipline of the fence and of the verb, and fixing every defect thirty times.
This project has already declared that failure twice — the four hand
copies of _excerpt+fence_scout, and the five parallel registries retired in
favor of COMMAND_SETS. Here thirty pro circles are thirty catalog rows and
ONE single code path.

Direction of the dependencies — deliberate
───────────────────────────────────────
    circle_pro  ──imports──>  circle          (never the other way round)

`run_pro()` is a FREE FUNCTION that receives an already built `Circle`, not
a method of Circle. This way `circle.py` knows nothing of the pro circles and there is no
circular import. The division: in circle.py the MECHANISMS (who can speak,
how a datum is fenced), here the CONTENTS (which circles exist).
`DataSlot` stays in circle.py because it is a mechanism — it describes a block of
fenced data, and _resolve_role_data needs it. `CircleSpec` is here
because it describes a circle, and circle.py must not know any.

How a pro circle is added
───────────────────────────────
An entry in the CATALOG. The minimal spec is one line:

    CircleSpec(key="x", formation=CIRCLE_KID, box="kingdom", manifest_ref="k2")

Everything else has a default equal to the behavior of before. `kw_only=True`
guarantees that adding a field here, some day, does not touch any of the
specs already written: the order of the fields never matters.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Optional

import circle as _c
import guardian as _g
from circle import (
    CIRCLE_MAIN, CIRCLE_KID, CIRCLE_ELDER, CIRCLE_TRAINING, CIRCLE_SUPER,
    FORMATION_ROLES, DataSlot,
)
# The CLOSED vocabulary of the archive destinations. It lives in notary
# because it is the one that resolves it; here it is read, to refuse at STARTUP a spec
# that declares an invented one. The direction is only one —
#     circle_pro ──imports──> notary
# and notary imports neither of the two: it receives the destination already
# resolved by the caller, and does not know what a pro circle is.
from notary import ARCHIVI

logger = logging.getLogger("Kingdom2.CirclePro")


# ── HOW A SPEC REACHES ITS RUNNER ─────────────────────────────────────────────
# Each formation takes the assembled text in a different place: the Kid Circle
# receives it as a positional payload, the Elder Circle in `content`, the Training
# in `research`. The Main has NO place to put it — it only has a subject —
# and the validator refuses a Main spec with input_parts instead of letting it
# vanish in silence.
# INVARIANT: every entry must have a destination for the payload. There was a
# check that refused input_parts on a formation with destination None —
# it became dead code when the Main received its payload, so it
# was removed. If one day a formation without payload is added, that
# check must be put back: without it, the assembled text would vanish in silence.
_RUNNER = {
    # The Main has had a payload since 28/07: before it did not, and the reason
    # given ("the Main proposes, the Elder digests") was a per-formation exception
    # disguised as technique. Now the five formations are
    # symmetric and a spec can use them all the same way.
    CIRCLE_MAIN:     ("run_main_circle",     "content"),
    CIRCLE_KID:      ("run_kid_circle",      "__positional__"),
    CIRCLE_ELDER:    ("run_elder_circle",    "content"),
    CIRCLE_TRAINING: ("run_training_circle", "research"),
    CIRCLE_SUPER:    ("run_super_circle",    "content"),
}

# The formations that accept a manifest. The Main does not take it.
_SUPPORTS_MANIFEST = {CIRCLE_KID, CIRCLE_ELDER, CIRCLE_SUPER, CIRCLE_MAIN}

# Sentinel for "use the one declared in the spec", distinct from None which
# means "off". An object and not a string: a sentinel string is
# a value that sooner or later somebody passes for real.
_DALLO_SPEC = object()

# What the CATALOG owns and no caller can override by passing it as an extra.
# Without this list, `run_pro(c, spec, inputs, circle_context="altra")` won in silence — because the extras were
# applied AFTER — and nullified the rule "the spec declares the box"
# precisely at the point where it was being enforced. Found
# by retrying it,
# not by reading it.
# `manifest_ref` is NOT in this list on purpose: it is a named parameter
# of run_pro, so it never ends up among the extras, and the Dragon overrides it
# legitimately with the value already filtered by the cap of the box. Putting it here
# would be a protection that seems to be there and does nothing.
_DEL_CATALOGO = ("circle_context", "slots", "inputs", "role_additions",
                 "comandi_consentiti",
                 # Who can make the circle FAIL is a permission exactly
                 # like `comandi_consentiti`, which is already in this list. Until
                 # 05/08 it was not there, and a caller could grant itself
                 # what the catalog denies — `run_pro(..., convoca_guardia=
                 # ("kid",))` on a spec that declares `()` made the
                 # circle be stopped by the Kid. No production caller did it,
                 # but it is precisely the class of hole this list exists
                 # to close, and it was kept closed on the twin permission and
                 # open on the new one. (External audit, finding R2.)
                 # Whoever must test a different permission — the benches — uses
                 # `dataclasses.replace(spec, convoca_guardia=(...))`, which
                 # rebuilds the frozen spec and RERUNS `__post_init__`:
                 # so the test goes through the same validation as
                 # production, instead of going around it.
                 "convoca_guardia",
                 # WHO SEES THE RAW PAYLOAD is a permission like the two
                 # above, not a formation preference. On 07/08 the field
                 # was born by copying the signature guard of `scout_enabled` —
                 # but `scout_enabled` IS a formation parameter,
                 # legitimately overridable, while "blind Oracle" is a
                 # SECURITY property of the circle. The wrong sibling was copied:
                 # without this line
                 # `run_pro(..., excerpt_chars=99999)` won in silence —
                 # the extras apply AFTER — and made a figure that the catalog declares blind
                 # able to see. Same class of hole as
                 # finding R2 on `convoca_guardia`, on the next field.
                 # (External audit, finding R4-1.)
                 "excerpt_chars",
                 "phase1_manifest_ref")


@dataclass(frozen=True, kw_only=True)
class InputPart:
    """A piece of the text the circle receives from outside.

    The Reflection concatenated four fields by hand with their headers:
    making it data instead of code is what avoids thirty assembly
    functions.

    ⚠️ 23/08 — HERE IT USED TO SAY "the Tower and the Recruit will have as
    many", and it has aged badly: measured today, EVERY entry of the
    catalog declares a SINGLE `input_part`, and with the reflection gone no
    production spec exercises the multiple case any more (several parts, optional,
    one without a header). It is not a defect — it is the design that got
    simplified — but it must be said, because the coverage of this class now lives
    in the bench (`test_circle_pro_guard` [2], fixture `MULTIPARTE`) and no
    longer in a real circle. Whoever touches `assemble_input` should look THERE.

    It is NOT a template language, and that is intended: only header + value,
    joined by an empty row. If a pro circle needed conditions or
    loops, that is NOT a spec — it is a method, and the two must be able to
    coexist as the five formations coexist today.

      key       which entry of `inputs` fills it
      header    literal header; "" = the value enters bare
      required  True  -> the piece is always there, even empty (reproduces the fields
                         that today are concatenated without `if`)
                False -> appears only if the value is not empty
    """
    key:      str
    header:   str = ""
    required: bool = False

    def __post_init__(self):
        if not isinstance(self.key, str) or not self.key.strip():
            raise ValueError(f"InputPart: 'key' dev'essere una stringa non vuota "
                             f"— ricevuto {self.key!r}.")
        if not isinstance(self.header, str):
            raise ValueError(f"InputPart(key={self.key!r}): 'header' dev'essere una "
                             f"stringa (\"\" per nessuna intestazione) — ricevuto "
                             f"{self.header!r}.")


@dataclass(frozen=True, kw_only=True)
class CircleSpec:
    """A custom circle, as data.

    Rules of evolution (valid for ever, they are the reason for kw_only):
      R1  every new field must be added with a default, and the order does not matter:
          a hundred specs already written are not touched.
      R2  the default of a new field must be THE BEHAVIOR OF BEFORE —
          same rule as the DB columns (muse_compress_allowed DEFAULT 1
          preserves, box_targets DEFAULT '' denies).

      key           name of the circle, key in the catalog
      formation     which of the five formations it reuses
      box           in which box it lives — DECLARED HERE AND ONLY HERE. It was the defect
                    that made the Reflection run from the wrong box: the
                    box lived in two places (the method and req.circle_context) and
                    nobody checked that they coincided.
      manifest_ref  which target it commands. None = mute, and it is the default:
                    a circle commands only if somebody writes it.
      subject       LITERAL text of the repository = task, never fenced.
                    Not needed for the Kid Circle: there the payload is the first
                    argument and the formation supplies the task.
      prompts       {ruolo: "file.md"} or {ruolo: ("file.md", fallback)} —
                    ADDITIVE on top of the base prompt, never a replacement.
      slots         the DataSlot: data of this circle to THESE figures.
      input_parts   how the text that arrives from outside is assembled.
      label         readable label, only for the reports.
    """
    key:          str
    formation:    str
    box:          str
    manifest_ref: Optional[str] = None
    # Only for CIRCLE_SUPER: the target of the INTERMEDIATE SYNTHESIS (Phase 1,
    # T3), distinct from that of Phase 2. In circle.py it is a parameter — and it
    # became one EXPLICITLY so that a custom circle could
    # use it — but the catalog had no field to declare it: it could
    # only be passed as an extra by the caller, that is the target of Phase 2
    # in the spec and that of Phase 1 somewhere else. Two places for a single
    # fact. None by default = the behavior of before (rule R2).
    phase1_manifest_ref: Optional[str] = None
    # None = the default of the formation (Kid and Main on, Elder off).
    # True/False = this circle decides. It is needed because the default of the Kid went
    # to ON on 29/07: without this field a pro circle that wants the
    # Scout off would find it on, and the choice would vanish in
    # silence. The Reflection is exactly that case.
    scout_enabled: Optional[bool] = None
    # HOW MUCH RAW PAYLOAD the figures AFTER the first see (the excerpt of
    # _data_block). None = the default of the formation (INPUT_EXCERPT_CHARS).
    # 0 = blind: only the reading of whoever opened, plus the targeted slots.
    # It is a trait of the CIRCLE, not of the caller — k1_tower is "Oracle
    # blind to the raw data" by design (DA_FARE §6), and the Dragon passes
    # no extra to run_pro: without this field the only way to get it
    # would be a line in the producer, that is the exact defect (the box in two
    # places) that this catalog exists to abolish. Same form and same
    # guard as `scout_enabled`: it applies only if the formation exposes it.
    excerpt_chars: Optional[int]  = None
    # THE PAYLOAD HOLDS THE REUNION UP, OR NOT. False (default, rule R2) = the
    # contract of the formation: in the Elder the `memory-only` mode (subject
    # yes, payload no) is declared and legitimate, and the Guardian lets through
    # a full subject with empty hands. True = the trait of the
    # CIRCLE: this circle exists to read ONE datum, and without that datum
    # the reunion makes no sense — the gate of run_pro checks ONLY the
    # assembled text, the subject does not count as substance. Same road
    # as the exception (CerchioVuoto -> Notary -> Tower): the anomaly stays
    # written down, as the Kid formation of the old reflection did for free.
    # Born with the News circle (07/08): the Kid->Elder switch silently lost
    # that protection, and an absent Journal would have bought three
    # full turns on the title alone.
    payload_obbligatorio: bool    = False
    # ── WHERE THE REASONING ENDS UP ──────────────────────────────────────
    # True = the verdict of the Oracle is DEPOSITED as a file inside the
    # box, in `{box}/news/`, next to `{box}/sessions/`. False (default =
    # behavior as ever, rule R2) = it lives only in the transcript and,
    # derived, in the memory of the Muse.
    #
    # WHY A FILE AND NOT A REGISTRY — order of the King, 15/08. The first
    # draft was a module with its own SQLite DB, christened like the twin
    # of K1's Journal, and it was wrong twice: that name collides with
    # `journal.py`, which is the constitution of the Kingdom and something else (K2 does NOT
    # have a twin of the Journal), and it invented an object for a job that
    # a file already does. A file is read with `cat`, sorted by name, found
    # without learning an API.
    # ⚠️ The dead name is not written here on purpose: a defunct identifier
    # left in a comment is what somebody greps and resurrects. The bench
    # `test_news_deposito.py [7]` goes red if it reappears in a module.
    #
    # WHY THE TRANSCRIPT THAT ALREADY EXISTS IS NOT ENOUGH. MEASURED on 15/08: the
    # Muse renames the consumed transcripts to `.done`, and the Librarian
    # deletes `*/sessions/*.done` older than `transcripts_keep_days`
    # (default 14 days, circle_librarian.py:130). A reasoning left
    # "in the box" would vanish by itself after two weeks, in silence. The
    # `news/` folder does not fall in that glob — it is what makes it a
    # deposit instead of a residue.
    #
    # ⚠️ IT IS A TRAIT OF THE CIRCLE, like payload_obbligatorio: the day a
    # second circle wants to deposit it will be ONE LINE IN ITS SPEC, not a
    # branch in the Dragon that names the circles one by one. A circle is data.
    #
    # ⚠️ It has NO relation to `manifest_ref`, and deriving it ("mute ⇒
    # deposits") is wrong in both directions: a circle that dispatches may
    # want to leave a trace of the WHY, and a mute circle may exist
    # only for the memory. Whoever deposits declares it.
    deposita_verdetto: bool       = False
    # WHITELIST of the commands this circle can see and emit.
    # None = all those of the target (behavior as ever, rule R2).
    # White and not black to fail CLOSED: a new command added to the
    # registry stays invisible to the circles that declare a list, until
    # somebody authorizes it. With a blacklist a new and
    # dangerous command would be visible by default to all the circles.
    # The same list applies at the TWO gates — manifest and delivery: hiding
    # a command does not prevent an Oracle from emitting it (see lawyer.py).
    commands:     Optional[tuple] = None
    # ── WHO CAN MAKE THIS CIRCLE FAIL ────────────────────────────────────
    # Role keys authorized to summon the Guardian by closing their own
    # turn with `SUBSTANCE: ABSENT` (guardian, layer C). () = nobody, and
    # it is the default: rule R2, the behavior of before.
    #
    # Why HERE and not in the prompt: stopping a circle is a PERMISSION, and the
    # permissions of this kingdom live in the catalog next to `commands`. A
    # prompt that taught the marker to a figure not listed here would
    # get nothing — the authorization is fail-closed. The opposite (a
    # figure that stops because a prompt told it to) would be a power that
    # is born inside the text, that is outside every gate.
    convoca_guardia: tuple      = ()
    # ── THE DECLARED FACT (layer B) ──────────────────────────────────────
    # Which entry of `inputs` carries the activity COUNTERS of the producer.
    # "" = layer B off, and it is the default.
    # It is not an InputPart: it is not text that a figure reads, it is a fact that
    # Python reads BEFORE summoning anybody. A stopped kingdom is recognized
    # this way at zero cost, instead of paying a turn to be told.
    attivita_key: str           = ""
    # ── WHERE THE FAILURE GOES ───────────────────────────────────────────
    # None = not declared -> the Tower (notary.ARCHIVIO_DEFAULT). A
    # circle that wants a different destination writes it here, and the Notary
    # receives it already resolved without knowing whose it is.
    #
    # ⚠ IT IS HERE that the decision on RECRUIT failures will be written — whether they
    # enter the Tower, or pass through it and are then moved. Today it is NOT
    # decided, and must not be guessed: the bench refuses a spec with box="recruit"
    # that does not declare `archivio` explicitly, so the choice is
    # mandatory the day that circle is written, and cannot slip
    # into a default taken in silence.
    archivio:     Optional[str] = None
    subject:      str           = ""
    prompts:      dict          = field(default_factory=dict)
    slots:        tuple         = ()
    input_parts:  tuple         = ()
    label:        str           = ""
    # ── THE TRIGGER (M1 of GARRISON_modifiche_richieste.md) ──────────────
    # It is read by circle_garrison.py, which is not a circle but the Garrison that
    # decides WHEN one opens. Three scalars and not a `Trigger` object:
    # an object would force this file to import circle_garrison,
    # that is the catalog to depend on the Garrison. The arrow goes the other
    # way, and these four fields are the only way to keep it.
    # None = no watch, and it is the default: a circle opens by itself
    # only if somebody writes it. Same form as `manifest_ref`.
    #
    # `batch` and `cooldown` are both MINIMUMS: neither of the two ever says
    # "open now". `max_wait` is the only upper limit, and the only one that
    # can open an incomplete batch — without it, a single envelope under a
    # big batch stays in the queue for ever, with no error anywhere.
    # The cooldown is never overridden: a max_wait shorter than a
    # cooldown is worth the cooldown.
    #
    # Here the FORM is validated (types, ranges); the NAME of the source is
    # validated by the Garrison against SORGENTI, when the watch is built —
    # circle_pro cannot know that list without importing
    # circle_garrison, which is the wrong arrow. The wrong form
    # fails at the import of the catalog, the wrong name at the construction
    # of the watch: both before any envelope.
    trigger_source:   Optional[str] = None
    trigger_batch:    int           = 1     # MINIMUM quantity of envelopes
    trigger_cooldown: float         = 0.0   # MINIMUM interval between two openings
    trigger_max_wait: float         = 0.0   # attesa MASSIMA: 0 = spento

    # ── validation AT CONSTRUCTION ───────────────────────────────────────────
    # A catalog is a module: building the specs IS the import. By putting the
    # checks here, a wrong spec fails at STARTUP, in one place only,
    # without a separate validator having to exist and without anybody
    # having to remember to call it. Same philosophy as _data_block, which does not
    # let itself be called without a verb.
    def __post_init__(self):
        for campo in ("key", "formation", "box"):
            val = getattr(self, campo)
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"CircleSpec(key={self.key!r}): '{campo}' dev'essere "
                                 f"una stringa non vuota — ricevuto {val!r}.")
        if self.formation not in FORMATION_ROLES:
            raise ValueError(
                f"CircleSpec(key={self.key!r}): formazione sconosciuta "
                f"{self.formation!r}. Ammesse: {sorted(FORMATION_ROLES)}.")

        parla = set(FORMATION_ROLES[self.formation])

        # THE CHECK THAT COUNTS. A role can be perfectly valid in absolute terms
        # and NEVER speak in this formation: a slot on 'oracle_training'
        # inside a Kid Circle spec is not an error, it is SILENCE — the datum
        # reaches nobody and the circle runs all the same. DataSlot alone
        # cannot notice, because it does not know in which formation it will end up.
        # Here the formation is declared, so it can be said.
        for slot in self.slots:
            if not isinstance(slot, DataSlot):
                raise ValueError(f"CircleSpec(key={self.key!r}): 'slots' deve contenere "
                                 f"DataSlot — trovato {type(slot).__name__}.")
            muti = sorted(set(slot.roles) - parla)
            if muti:
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): lo slot {slot.key!r} nomina "
                    f"{muti}, che in una formazione {self.formation!r} non "
                    f"parla mai: quel dato non raggiungerebbe nessuno. "
                    f"Qui parlano: {sorted(parla)}.")

        for ruolo, val in (self.prompts or {}).items():
            if ruolo not in parla:
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): prompt per il ruolo {ruolo!r}, "
                    f"che in una formazione {self.formation!r} non parla mai. "
                    f"Qui parlano: {sorted(parla)}.")
            def _strato_ok(v):
                return (isinstance(v, str) and v.strip()) or (
                    isinstance(v, tuple) and len(v) == 2
                    and all(isinstance(x, str) for x in v) and v[0].strip())

            if isinstance(val, list):
                # An EMPTY list would pass in silence as "no layer":
                # the role would lose its voice without anybody saying so.
                ok = bool(val) and all(_strato_ok(v) for v in val)
            else:
                ok = _strato_ok(val)
            if not ok:
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): prompts[{ruolo!r}] dev'essere "
                    f'"file.md", ("file.md", fallback), oppure una LISTA non vuota '
                    f"di questi due (piu' strati sullo stesso ruolo, nell'ordine "
                    f"dichiarato) — ricevuto {val!r}.")

        for p in self.input_parts:
            if not isinstance(p, InputPart):
                raise ValueError(f"CircleSpec(key={self.key!r}): 'input_parts' deve "
                                 f"contenere InputPart — trovato {type(p).__name__}.")
        # AFTER the type check: here p.key is read, and on a malformed
        # input_parts a comprehension would blow up with an
        # AttributeError instead of an error that says what to do.
        # A key used BOTH as an InputPart AND as a slot delivers the same
        # text twice to the same figure: once in the payload everybody sees,
        # once in the reserved block. Tokens paid twice and a prompt that
        # repeats itself — and whoever writes it almost always wanted one OR the other.
        # Measured: with the same `key` the datum appears 2 times in the turn.
        doppie = sorted({p.key for p in self.input_parts}
                        & {s.key for s in self.slots})
        if doppie:
            raise ValueError(
                f"CircleSpec(key={self.key!r}): {doppie} compare sia in "
                f"input_parts sia in slots — quel testo arriverebbe due volte "
                f"alla stessa figura. Scegli: nel payload lo vedono tutti, in "
                f"uno slot solo i ruoli che nomini.")

        if self.commands is not None:
            if not isinstance(self.commands, (tuple, list)):
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): 'commands' dev'essere None "
                    f"(tutti) o una tupla di nomi — ricevuto {self.commands!r}.")
            # EMPTY WHITELIST (audit R4-4). `commands` without `manifest_ref`
            # is refused below because it is "a permission believed given
            # and not arrived": `commands=()` WITH a target is the same
            # case in reverse — a circle that declares it commands
            # and cannot emit anything. Whoever wants a mute circle removes
            # `manifest_ref`, and says it in one place only.
            if len(self.commands) == 0:
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): 'commands' vuota — questo "
                    f"cerchio dichiara un bersaglio e non puo' emettere nulla. "
                    f"Per un cerchio muto togli 'manifest_ref'; per uno che "
                    f"comanda, elenca i comandi.")
            if not all(isinstance(c, str) and c.strip() for c in self.commands):
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): 'commands' contiene un "
                    f"elemento che non e' un nome — {self.commands!r}.")
            doppi = sorted({c for c in self.commands
                            if list(self.commands).count(c) > 1})
            if doppi:
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): 'commands' ripete {doppi}. "
                    f"Un doppione non allarga nessun permesso: e' un refuso.")
            # NORMALIZATION: a list is accepted but becomes a tuple. The spec
            # is frozen and the whitelist is STAMPED on the sessions
            # (pro_commands): a permission must not be a mutable object
            # that somebody can widen after the fact. object.__setattr__
            # because the dataclass is frozen — it is the only point that writes.
            if isinstance(self.commands, list):
                object.__setattr__(self, "commands", tuple(self.commands))
            # A whitelist without target limits nothing AT
            # CONSTRUCTION: a circle without manifest_ref does not SHOW commands.
            # ⚠️ But "does not show" was not "does not dispatch": relay_outbound reads
            # `pro_commands`, and a mute one stamped it to None (=ALL), that is with the
            # WIDEST delivery permission of the catalog (audit 07/08 evening,
            # reproduced). Closed at the STAMP in run_pro (pro_commands=() for the
            # mutes), not here: the grammar of the spec stays "mute = no
            # manifest_ref" (R4-4), and this line keeps refusing a
            # whitelist declared without target — which would anyway be
            # a permission believed and not given.
            if self.manifest_ref is None:
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): 'commands' senza "
                    f"'manifest_ref' non limita nulla — questo cerchio non "
                    f"comanda niente. Togli 'commands', o dichiara il bersaglio.")
            # PHANTOM NAMES: a typo ('jobb' for 'job') is a power less,
            # in silence. Here it is said. It does not RAISE: the registry of the
            # kingdom may not be loadable when the spec is built,
            # and a catalog that does not import is worse than a missing permission.
            try:
                import lawyer
                # 20/12 (dafare 273): asked quietly. A manifest_ref may name a
                # link (circle_links.py) that this process has not declared:
                # the catalogue must import without a warning at every start.
                import circle_links
                reali = circle_links.manifest_for(self.manifest_ref)
                if reali is not None:
                    lawyer.verifica(self.commands,
                                    [c.name for c in reali.commands],
                                    dove=f"CircleSpec({self.key!r})")
            except Exception:
                pass

        if self.phase1_manifest_ref is not None:
            if self.formation != CIRCLE_SUPER:
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): 'phase1_manifest_ref' ha senso "
                    f"solo per {CIRCLE_SUPER!r}, che ha due fasi — una formazione "
                    f"{self.formation!r} ne ha una sola e quel valore non "
                    f"arriverebbe da nessuna parte.")
            if not isinstance(self.phase1_manifest_ref, str) \
                    or not self.phase1_manifest_ref.strip():
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): 'phase1_manifest_ref' dev'essere "
                    f"None o una stringa non vuota — ricevuto "
                    f"{self.phase1_manifest_ref!r}.")

        # ── convoca_guardia: same check as `prompts` and `slots` ──────────
        # A role that in THIS formation never speaks is not a harmless
        # error: it is a permission believed given that reaches
        # no turn — silence, that is the worst form of failure.
        # TYPE AND FREEZING OUTSIDE the branch (audit R4-4): `if
        # self.convoca_guardia:` is false on an EMPTY LIST, which therefore
        # skipped everything — no type check, no freezing — and the
        # `frozen=True` spec was left with a mutable and unhashable field,
        # that is exactly what the comment below declares impossible.
        # The type is always checked; the check on the roles only if something
        # is declared.
        if not isinstance(self.convoca_guardia, (tuple, list)):
            raise ValueError(
                f"CircleSpec(key={self.key!r}): 'convoca_guardia' dev'essere "
                f"una tupla di chiavi di ruolo — ricevuto "
                f"{self.convoca_guardia!r}.")
        # Frozen like `commands`, and for the same reason: the permission
        # travels to the runners and must not be an object that somebody
        # can widen after the fact.
        if isinstance(self.convoca_guardia, list):
            object.__setattr__(self, "convoca_guardia",
                               tuple(self.convoca_guardia))
        if self.convoca_guardia:
            muti = sorted(set(self.convoca_guardia) - parla)
            if muti:
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): 'convoca_guardia' nomina "
                    f"{muti}, che in una formazione {self.formation!r} non parla "
                    f"mai: quel permesso non raggiungerebbe nessun turno. "
                    f"Qui parlano: {sorted(parla)}.")

        if self.attivita_key:
            if not isinstance(self.attivita_key, str):
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): 'attivita_key' dev'essere "
                    f'"" (spento) o il nome di una voce di inputs — ricevuto '
                    f"{self.attivita_key!r}.")
            # A key that is ALSO an InputPart or a slot would mean
            # that the same counters travel both as a fact for Python and
            # as text for a figure. They are two different things and whoever writes it
            # wanted one.
            collisa = ({p.key for p in self.input_parts}
                       | {sl.key for sl in self.slots})
            if self.attivita_key in collisa:
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): 'attivita_key' "
                    f"{self.attivita_key!r} e' anche un input_part o uno slot. "
                    f"I contatori di attivita' sono un fatto che legge Python "
                    f"prima di convocare, non testo che una figura legge.")

        # RECRUIT MUST CHOOSE, and the refusal lives HERE and not only in the bench.
        # The bench stays (it also exercises a fake transgressor), but an invariant
        # that lives only in the bench can be bypassed by not running it, and this costs
        # three lines at runtime — where it cannot be skipped. Whether recruit failures
        # enter the Tower, or pass through it and are then moved, is NOT
        # decided: `None` (= the Tower) would be a plausible answer given to a
        # question nobody asked. (Granted to an external audit: it was
        # right — `__post_init__` already refuses the invalid `archivio`, and
        # this rule sits next to that one.)
        if self.box == "recruit" and self.archivio is None:
            raise ValueError(
                f"CircleSpec(key={self.key!r}): un cerchio della box 'recruit' "
                f"deve dichiarare 'archivio' esplicitamente — {list(ARCHIVI)}. "
                f"Dove vanno i fallimenti recruit non e' deciso, e il default "
                f"non deve poter rispondere al posto di chi decide.")

        if self.archivio is not None and self.archivio not in ARCHIVI:
            raise ValueError(
                f"CircleSpec(key={self.key!r}): 'archivio' dev'essere None "
                f"(non dichiarato -> la Torre) o uno di {list(ARCHIVI)} — "
                f"ricevuto {self.archivio!r}.")

        if self.manifest_ref is not None:
            if not isinstance(self.manifest_ref, str) or not self.manifest_ref.strip():
                raise ValueError(f"CircleSpec(key={self.key!r}): 'manifest_ref' dev'essere "
                                 f"None o una stringa non vuota — ricevuto "
                                 f"{self.manifest_ref!r}.")
            if self.formation not in _SUPPORTS_MANIFEST:
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): la formazione {self.formation!r} "
                    f"non accetta un manifest.")

        if self.excerpt_chars is not None:
            # bool before int: True is an int in Python, and "cieco=True" is not
            # a number of characters — it is almost always a typo.
            if isinstance(self.excerpt_chars, bool) \
                    or not isinstance(self.excerpt_chars, int) \
                    or self.excerpt_chars < 0:
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): 'excerpt_chars' dev'essere "
                    f"None (default della formazione) o un intero >= 0 "
                    f"(0 = figure successive cieche sul payload) — ricevuto "
                    f"{self.excerpt_chars!r}.")

        if not isinstance(self.payload_obbligatorio, bool):
            # A flag is a flag: "1", "yes", None here are typos that
            # would change the gate in silence (truthiness).
            raise ValueError(
                f"CircleSpec(key={self.key!r}): 'payload_obbligatorio' "
                f"dev'essere un bool (False = contratto della formazione, "
                f"True = il payload regge la riunione da solo) — ricevuto "
                f"{self.payload_obbligatorio!r}.")
        if self.payload_obbligatorio \
                and _RUNNER.get(self.formation, (None, None))[1] == "__positional__":
            # On a POSITIONAL formation (today the Kid) the payload is ALREADY
            # mandatory: run_pro puts in _fonti only {"payload": text},
            # without the subject, so an empty payload is already stopped.
            # `payload_obbligatorio=True` here would change NOTHING, and a
            # flag that does nothing is the protection that seems to be there
            # (same reason why scout_enabled/excerpt_chars raise on
            # a formation that does not expose them). It must be declared ONLY where
            # it changes something: the formations with a subject (Main, Elder,
            # Training, Super), where the subject would otherwise hold the
            # reunion up alone.
            raise ValueError(
                f"CircleSpec(key={self.key!r}): 'payload_obbligatorio=True' "
                f"non ha effetto sulla formazione {self.formation!r}, che "
                f"riceve il payload come posizionale — li' e' gia' "
                f"obbligatorio. Toglilo, o e' un permesso che si crede di "
                f"aver dato e non c'e'.")

        if not isinstance(self.deposita_verdetto, bool):
            # Same reason as payload_obbligatorio: a flag is a flag.
            # "1"/"yes"/None here would switch the deposit on (or off)
            # by truthiness, that is in silence — and a verdict not
            # deposited leaves no symptom behind: it is found out
            # the day a reader opens the folder and finds nothing.
            raise ValueError(
                f"CircleSpec(key={self.key!r}): 'deposita_verdetto' dev'essere "
                f"un bool (True = il verdetto finisce come file in "
                f"{{box}}/news/) — ricevuto {self.deposita_verdetto!r}.")

        # ── the trigger: the FORM is validated here, the NAME is validated by the Garrison ─
        # The TYPES of the knobs are ALWAYS checked, source or not (audit
        # R4-4, fourth point): `trigger_batch="ciao"` without a source fell
        # in the `elif` branch — "ciao" != 1 is true — and came out with the message of the
        # knobs-without-source, which sends you to remove the knob instead of
        # fixing the type. A wrong type must give the type error.
        if not isinstance(self.trigger_batch, int) \
                or isinstance(self.trigger_batch, bool):
            raise ValueError(
                f"CircleSpec(key={self.key!r}): 'trigger_batch' dev'essere "
                f"un intero (1 = apri a ogni busta) — ricevuto "
                f"{self.trigger_batch!r}.")
        for campo in ("trigger_cooldown", "trigger_max_wait"):
            val = getattr(self, campo)
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): {campo!r} dev'essere un "
                    f"numero di secondi — ricevuto {val!r}.")
            if not math.isfinite(val):
                # 21/12 (the twin of circle_garrison.Watch): a NaN passes every «< 0» below,
                # and a NaN cooldown is no cooldown at all.
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): {campo!r} must be a finite number of "
                    f"seconds — got {val!r}.")
        if self.trigger_source is not None:
            if not isinstance(self.trigger_source, str) \
                    or not self.trigger_source.strip():
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): 'trigger_source' dev'essere "
                    f"None (nessun presidio) o il nome di un canale — ricevuto "
                    f"{self.trigger_source!r}.")
            if self.trigger_batch < 1:
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): 'trigger_batch' dev'essere "
                    f">= 1 (1 = apri a ogni busta) — ricevuto "
                    f"{self.trigger_batch!r}.")
            for campo in ("trigger_cooldown", "trigger_max_wait"):
                if getattr(self, campo) < 0:
                    raise ValueError(
                        f"CircleSpec(key={self.key!r}): {campo!r} negativo — "
                        f"un intervallo di secondi non puo' esserlo.")
            if self.trigger_max_wait > 0 and self.trigger_batch == 1:
                # With batch=1 it already opens at the first envelope: max_wait can
                # never fire sooner, so it does NOTHING. It is a permission that
                # is believed given and did not arrive — the same case as
                # `commands` without `manifest_ref`, and it is treated the same.
                raise ValueError(
                    f"CircleSpec(key={self.key!r}): 'trigger_max_wait' con "
                    f"'trigger_batch'=1 non fa niente — con batch 1 si apre "
                    f"gia' alla prima busta. Alza il batch, o togli max_wait.")
        elif (self.trigger_batch != 1 or self.trigger_cooldown != 0.0
              or self.trigger_max_wait != 0.0):
            # Knobs without a source regulate nothing: it is almost always a
            # trigger believed declared that did not arrive.
            # Same reasoning as `commands` without `manifest_ref`.
            raise ValueError(
                f"CircleSpec(key={self.key!r}): manopole trigger_* dichiarate "
                f"senza 'trigger_source' — non regolano niente. Dichiara il "
                f"canale, o togli le manopole.")


# ── ASSEMBLAGGIO E CARICAMENTO ────────────────────────────────────────────────
def assemble_input(spec: CircleSpec, inputs: dict) -> str:
    """The declared pieces, joined by an empty row. Nothing else.

    ONE MORE RULE, AND IT CLOSES A MEASURED LIE (05/08). With `required=True`
    the header was written even without a value, so a Reflection with
    ALL the inputs empty did not produce "" but 84 characters of headers alone:

        '═══ <first header> ═══\n\n\n═══ <second header> ═══\n'
        len=84 · bool=True · strip-bool=True

    That is, a guard written as `if not testo` would have been green for
    ever and would NEVER have fired on the circle it was born for — and the Kid
    saw a fence with two headers inside and the task "analyse it and
    name what is actually there".

    I do not cure it by stripping the headers downstream (it would be a heuristic on the
    text): I cure it WHERE THE TRUTH IS, that is on the pieces. If NO declared
    piece has substance, the assembled text is empty — because it is empty.

    Zero changes in every case where at least one piece has a value:
    `required=True` keeps producing its empty header in the
    PARTIAL case, which is the case it exists for (and which the Kid's prompt already handles:
    "If a source is empty or missing, say so plainly").
    """
    sostanza = False
    parti = []
    for p in spec.input_parts:
        val = (inputs or {}).get(p.key, "")
        if val is None:
            val = ""
        if not isinstance(val, str):
            raise TypeError(
                f"assemble_input({spec.key!r}): inputs[{p.key!r}] dev'essere una "
                f"stringa — ricevuto {type(val).__name__}.")
        if not _g.vuoto(val):
            sostanza = True
        if not val and not p.required:
            continue
        parti.append(f"{p.header}\n{val}" if p.header else val)
    if not sostanza:
        return ""
    return "\n\n".join(parti)


def _strati(val) -> list:
    """Normalizes the value of prompts[role] into a list of (file, fallback).

    Three forms, a single road downstream:
        "file.md"                          -> one layer, no fallback
        ("file.md", "fallback")            -> one layer
        [("a.md", "fb"), "b.md"]           -> two layers, in this order
    The LIST form is the only multiple one: a tuple always stays the pair
    (file, fallback), otherwise ("a.md", "b.md") would be indistinguishable from a
    file with its fallback.
    """
    if isinstance(val, list):
        return [(v, "") if isinstance(v, str) else tuple(v) for v in val]
    return [(val, "") if isinstance(val, str) else tuple(val)]


def resolve_prompts(spec: CircleSpec) -> dict:
    """{role: text} — the circle's files, loaded once per session.

    Several files on a role are concatenated IN THE DECLARED ORDER, separated by
    an empty row. It serves for the case in which a role has both its circle voice
    and an operational repository reference: both are TASK
    (literal text of this repository), so both go in the system,
    not in a data slot. A slot would fence them with the instruction not to
    let oneself be influenced by them — which for a reference on the commands to emit
    is the exact opposite of what is needed.
    """
    out = {}
    for ruolo, val in (spec.prompts or {}).items():
        pezzi = []
        for nome, fallback in _strati(val):
            testo = _c._load_prompt(nome, fallback)
            if testo:
                pezzi.append(testo)
        if pezzi:
            out[ruolo] = "\n\n".join(pezzi)
    return out


# ── THE ONLY EXECUTION PATH ───────────────────────────────────────────────────
async def run_pro(circle_obj, spec: CircleSpec, inputs: Optional[dict] = None,
                  *, manifest_ref=_DALLO_SPEC, **extra):
    """Runs a pro circle. Thirty specs, this single function.

    `manifest_ref` can be overridden — the Dragon passes anyway the value already
    filtered by the cap of the box, and None turns the manifest off altogether. The
    default sentinel "__spec__" means "the one declared in the spec", and
    is distinguished from None, which means "off".
    """
    inputs = inputs or {}
    nome_runner, dove = _RUNNER[spec.formation]
    runner = getattr(circle_obj, nome_runner)

    # THE BOX, ONCE ONLY — and this is the half that was missing.
    #
    # The spec declares `box`, and run_pro puts it in the session. But the Circle
    # object was built BEFORE, by the Dragon, from
    # `req.circle_context`: from there come box_targets, box_prompts, box_files,
    # memory_domains, grade_pin, box_name and the transcripts folder. If the
    # two diverge, the circle registers in one box and runs with the wiring of
    # another — in silence. It is not theoretical: prince.py documents that the
    # reflection ran from the `default` box until somebody noticed,
    # and the only thing that prevented it was a line in a producer.
    #
    # With thirty pro circles it would be thirty lines in thirty producers. Here
    # it is checked once for all. Fail-closed: it refuses instead of
    # guessing which of the two boxes is the right one.
    #
    # Comparison on the SANITIZED name on both sides because the Dragon
    # passes box_name=_safe_box_dirname(req.circle_context): comparing the
    # raw one with the sanitized one would give false alarms on any box with a
    # non-alphanumeric character.
    grezzo = (getattr(circle_obj, "box_name", "") or "").strip()
    if grezzo and _c._safe_box_name(grezzo) != _c._safe_box_name(spec.box):
        # WARNING, not error — and the difference is a choice, not a convenience.
        #
        # I had written a hard refusal here, and the circles' bench turned
        # red on 103 checks: its helper builds every Circle with
        # box_name="test". The bench was not the one at fault. `box_name` is a
        # DECORATIVE field — it serves the name of the transcripts folder and the
        # messages — and the legitimate callers (benches, CLI) fill it as
        # they like. Resting a gate on it means killing good sessions
        # for a cosmetic difference, and it is exactly the "invented
        # constraint" that the rules of the project forbid: a limit is to be added
        # only if it closes a PROVEN hole.
        #
        # What is really closed: the box is no longer declared twice —
        # it lives in the spec and that is all, and the method of the Reflection no longer
        # names it. What stays open: the Dragon builds the Circle from
        # `req.circle_context` BEFORE knowing which pro circle will run, and if
        # that does not coincide with spec.box the wiring (targets, prompts,
        # files, memory) comes from the other box. Really closing it means
        # doing it where both facts are authoritative, that is in the Dragon, and it is
        # a design decision — not one to be taken on the quiet here.
        logger.warning(
            f"[PRO] {spec.key}: lo spec vive nella box {spec.box!r} ma il Circle "
            f"e' cablato per {grezzo!r} — bersagli, prompt, file e memoria "
            f"verrebbero da un'altra box. Se non e' un banco di prova, e' un bug "
            f"del chiamante.")

    # ── THE GUARD · LAYER B — the declared fact ──────────────────────────────
    # BEFORE assembling and before every turn. Whoever produces the envelope already knows
    # whether something happened in the kingdom; if it declares it in counters, here the
    # stopped kingdom is recognized at zero cost. Off by default
    # (attivita_key=""): a circle that does not declare it degrades to layer C.
    if spec.attivita_key:
        _g.controlla_attivita((inputs or {}).get(spec.attivita_key),
                              cerchio=spec.key)

    testo = assemble_input(spec, inputs)

    # ── THE GUARD · LAYER A — here, and again in the runners ─────────────────
    # Two gates, one single rule, like `lawyer`: they cannot diverge
    # because they call the same function and raise the same type. They are not
    # redundant — they sit at two different LEVELS of the stack, and a direct
    # call to a runner (CLI, benches, the Garrison of tomorrow) must not be able to
    # bypass the Guardian just because it did not pass through here.
    #
    # This gate checks EXACTLY what the runner will receive — never
    # something more or less, or the two could disagree. What it
    # adds is the DIAGNOSIS: it is the only point that knows the spec, so it is
    # the only one that can say WHICH declared keys arrived empty.
    if dove == "__positional__":
        _fonti = {"payload": testo}
    elif spec.payload_obbligatorio:
        # The trait of the circle (see the field): the subject does NOT hold the
        # reunion up alone, so it does not enter among the sources. The gate of the
        # runner stays wider (the contract of the formation, e.g. the
        # memory-only of the Elder, does not change for the others): here we are
        # STRICTER, never less — no road bypasses the
        # Guardian by going through run_pro.
        _fonti = {(dove or "content"): testo}
    else:
        _fonti = {"subject": spec.subject, (dove or "content"): testo}
    try:
        _g.controlla(cerchio=spec.key, **_fonti)
    except _g.CerchioVuoto as _vuoto:
        _vuoto.dettaglio["input_keys_empty"] = sorted(
            p.key for p in spec.input_parts
            if _g.vuoto((inputs or {}).get(p.key, "")))
        _vuoto.dettaglio["input_keys_declared"] = sorted(
            p.key for p in spec.input_parts)
        raise

    kwargs = {
        "circle_context": spec.box,
        "role_additions": resolve_prompts(spec),
        "slots":          spec.slots,
        "inputs":         inputs,
        # The permission to make this circle fail travels with the circle, not
        # with the box: two pro circles in the same box do not contaminate each other.
        "convoca_guardia": spec.convoca_guardia,
    }
    if spec.scout_enabled is not None:
        # Only the formations that expose it; for the others it is a
        # declared and wired choice (see _elder_open_turn), not a parameter.
        import inspect as _i
        if "scout_enabled" in _i.signature(runner).parameters:
            kwargs["scout_enabled"] = spec.scout_enabled
        else:
            raise ValueError(
                f"CircleSpec(key={spec.key!r}): la formazione {spec.formation!r} "
                f"non espone scout_enabled — li' lo Scout e' una scelta cablata. "
                f"Togli il campo dallo spec.")
    if spec.excerpt_chars is not None:
        # Same signature guard as scout_enabled, and for the same reason:
        # today all five formations expose it, but a future formation
        # that did not expose it must REFUSE the spec instead of
        # silently ignoring "blind Oracle" — which is a security property
        # of the circle, not a style preference.
        import inspect as _i
        if "excerpt_chars" in _i.signature(runner).parameters:
            kwargs["excerpt_chars"] = spec.excerpt_chars
        else:
            raise ValueError(
                f"CircleSpec(key={spec.key!r}): la formazione {spec.formation!r} "
                f"non espone excerpt_chars. Togli il campo dallo spec.")
    if spec.formation in _SUPPORTS_MANIFEST:
        kwargs["manifest_ref"] = (spec.manifest_ref if manifest_ref is _DALLO_SPEC
                                  else manifest_ref)
        # The whitelist ALWAYS travels with the manifest, even when the
        # target is overridden by the caller: it belongs to the circle, not to the
        # target.
        kwargs["comandi_consentiti"] = spec.commands
    if spec.formation == CIRCLE_SUPER and spec.phase1_manifest_ref is not None:
        # This too goes through the cap of the box like all the others: it is the
        # gate in _manifest_block that decides whether the block is rendered.
        kwargs["phase1_manifest_ref"] = spec.phase1_manifest_ref

    # The extras serve the parameters of the FORMATION (scout_enabled, spins,
    # domain_hint...), not to rewrite the circle.
    rubati = [k for k in extra if k in _DEL_CATALOGO]
    if rubati:
        raise ValueError(
            f"run_pro({spec.key!r}): {sorted(rubati)} li dichiara il catalogo e "
            f"non si scavalcano da qui — altrimenti lo spec smette di essere la "
            f"fonte di verita' su dove il cerchio vive e cosa vede. Cambia lo "
            f"spec, oppure usa una formazione diversa.")
    kwargs.update(extra)

    logger.info(f"[PRO] {spec.key} — formazione={spec.formation} box={spec.box} "
                f"manifest={kwargs.get('manifest_ref')!r}")

    if dove == "__positional__":
        sessione = await runner(testo, **kwargs)
    elif dove is not None:
        kwargs[dove] = testo
        sessione = await runner(spec.subject, **kwargs)
    else:
        sessione = await runner(spec.subject, **kwargs)

    # THE STAMP. The session leaves here and ends up at the Prince, who must
    # apply the SAME whitelist at delivery. Without this, the Prince
    # would only know the box, and a command hidden from the Oracle but emitted anyway
    # would go out all the same — hiding is not preventing.
    # setattr and not a parameter of the runners: there are five runners and they must not
    # know what a pro circle is. The Super returns two phases: both are
    # stamped. (20/12: the Prince delivers the commands of ONE phase only, the
    # closing one, phase 2 — prince._relay_outbound. Phase 1 keeps its stamp as
    # a record of what it was shown.)
    for s in (sessione, getattr(sessione, "phase1", None),
              getattr(sessione, "phase2", None)):
        if s is not None and hasattr(s, "session_id"):
            try:
                s.pro_key = spec.key
                # THE WHITELIST AT DELIVERY, stamped on the session and
                # read by prince.relay_outbound. It is NOT the raw `spec.commands`:
                # a MUTE circle (manifest_ref=None) has `commands=None`, and
                # `None` in lawyer.permesso means "ALL" — that is, a circle
                # without manifest could dispatch ANY command that the
                # Oracle emits on its own (an echo from the edicts in the Journal
                # is enough). "Mute at the render" (no manifest shown) is NOT
                # "mute at delivery": the first gate looks at manifest_ref,
                # this one looks at pro_commands, and the two diverged.
                #   manifest_ref None  -> mute        -> () (no dispatch)
                #   manifest_ref set   -> commands or None (all those of the
                #                         target), as ever — R2 intact.
                # Consistent with R4-4, which already decided that "mute = no
                # manifest_ref" (a spec cannot declare commands=()): here
                # the same truth is DERIVED at the stamp, without touching the
                # grammar of the spec. lawyer.py:52 documents the semantics:
                # "() = the circle reasons but does not dispatch".
                s.pro_commands = (spec.commands
                                  if spec.manifest_ref is not None else ())
                # 20/12 (dafare 273) — THE TARGET OF THE DELIVERY is what the
                # closing turn was really shown, not what the spec declares:
                # the Dragon can mute the manifest (override), the box can lose
                # the target, the manifest can fail to resolve, and in all three
                # the Oracle saw no command — so the session delivers none.
                # Written HERE and nowhere else: only a run_pro session can
                # deliver (the Prince asks for pro_key and pro_target together).
                s.pro_target = getattr(s, "manifest_shown", "") or ""
            except Exception:
                pass
    return sessione


# The fallbacks of the circles live HERE, not in circle.py: they are CONTENT of a
# circle, and circle.py declares of itself "in circle.py the MECHANISMS, here the
# CONTENTS... circle.py must not know any".
#
# 23/08 — HERE WERE _ORACLE_REFLECTION_FALLBACK and _KID_REFLECTION_FALLBACK,
# gone with their circle. They were not a shared mechanism: only the REFLECTION
# spec named them (`grep` before removing them: two references, both in
# that spec), so leaving them here would have meant keeping alive the text of
# a circle that no longer runs — the same class of refusal that circle.py already
# applies to dead code. Whoever looks for that text finds it in the release note of
# 23/08 and in git, which is where a retired thing should be looked for.

# The circles of this catalog that talked to another kingdom are not in this
# copy. Two stay: `recruit`, and `outpost_report`, the example of a circle
# linked to a program. A new circle is an entry below, as the docstring at the
# top of the file says.

OUTPOST_REPORT_COOLDOWN_S = 300.0   # 5 min between two circles opened by Outpost's reports

# The recruit — FOURTH catalog entry (item 63, block 2). Kid formation
# like the Reflection (the kid opens on the payload, which here is the Inspector's
# verdict), not Elder like k1_tower: here there is no previous reading
# to verify, it is the Kid who opens the reunion.
#
# MUTE BY DESIGN (manifest_ref=None, commands absent by construction —
# CircleSpec refuses commands with the manifest off): the directive goes back to the King,
# the circle does not dispatch by itself. A decision already made, not an oversight.
#
# WHO SEES WHAT:
#   kid          the Inspector's verdict (positional payload — see run_pro,
#                __positional__ branch: for the Kid Circle it is ALWAYS substance,
#                subject does not exist for this formation);
#   elder        ONLY the recruiter's catalog (market: what exists today,
#                prices) — VERB_OPENS: nobody read it before him;
#   oracle_close ONLY the current wiring (chains(): which env slot holds
#                which model, NOW) — VERB_CLOSES: verifies the decision
#                against the real state, does not take orders from its content.
#
# excerpt_chars=0: elder and oracle_close do NOT review the raw verdict of the
# kid a second time — each stays on its own targeted slot. Same
# philosophy as "Oracle blind to the raw data" of k1_tower (DA_FARE §6),
# applied here to keep each turn on its own data instead of rereading
# the others'.
#
# WIRED on 11/08 (DA_FARE item 63): `k2_commands.py` declares `recruit_open`,
# `circle_dragon` routes it, `build_recruit_request` queues the reunion.
# ⚠ This line said "NOT YET WIRED: no caller opens this
# reunion in production — the K2 command is missing (§7 of the DA_FARE, block 3)", and
# it survived THE VERY CHANGE that made it false, for thirteen days
# (corrected on 24/08). The comment sat above the spec, the change in three other
# files: none of the three diffs crossed it. box="recruit", not "recruitment":
# the box was not renamed, it is a job of its own (19 places, found
# a dangerous find-and-replace on seeds that already exist).
# Blacklist (Elder, decided on 11/08) and spare keys for the oracle:
# postponed, not in this spec — they require the item on key rotation
# still open.
RECRUIT = CircleSpec(
    key="recruit",
    # 30/08 (item 118, closing) — WITHOUT THIS THERE IS NO CLOSING. The
    # Oracle's verdict lived only in the transcript, and the transcript the Muse
    # renames and the Librarian deletes after 14 days: `recruit_close`
    # would have had to read the reunion's choices from a file that expires.
    # Here the deposit is a file in `{box}/news/`, with the session_id in the name —
    # which is also the thread to the photo of the handles (see `close_recruit_
    # request`): the same reunion is found from both sides without anyone
    # having to retype anything by hand.
    deposita_verdetto=True,
    label="Model Recruitment Review",
    formation=CIRCLE_KID,
    box="recruit",
    manifest_ref=None,
    # CONFIRMED by the King (11/08): Scout off on the Kid. Today it is already off
    # through the env (.env.k2: KID_SCOUT_ENABLED=0, inherited because the
    # box has the pin at -1) — but a circle that wants the Scout off MUST
    # declare it in its own spec (see circle.py:332-336, the same lesson
    # already learned with the Reflection: it used to inherit the switch-off from the
    # default, and with the default flipped it would have found it on without
    # anybody having asked for it). KID_SCOUT_ENABLED is a knob of
    # DEPLOYMENT — a different .env and the King's decision would vanish without an
    # error. Here it is a fact of the circle, no longer an inheritance.
    scout_enabled=False,
    excerpt_chars=0,
    # CONFIRMED by the King (11/08): recruit failures go to the Tower, like
    # all the others. No longer provisional.
    archivio="tower",
    input_parts=(
        InputPart(key="inspector_verdict",
                  header="═══ INSPECTOR VERDICT — models currently in service ═══",
                  required=True),
    ),
    slots=(
        DataSlot(key="recruiter_catalog",
                 # ⚠ The label is the FIRST line the figure reads, and it said
                 # "MARKET CATALOG … what exists today": it promised the whole
                 # market while the render, corrected on 24/08, sends a
                 # filtered view of it. The fix went to the render and not
                 # to the label that frames it — rule 10 applied to the
                 # neighbor instead of the twin (external audit, finding 6).
                 label="CANDIDATE MODELS (recruiter — a filtered view of today's market)",
                 verb=_c.VERB_OPENS,
                 roles=("elder",),
                 # 24/08 — DERIVED from the WORST case, not from a sample. The render is
                 # `candidates(limit=60)`; the line is `{model_id:<44}` and an id
                 # longer than 44 is not cut, it STICKS OUT. The real ids of
                 # openrouter reach 45+ and the `:free` suffix adds 5:
                 # worst line ~97 chars, so 60*98 + header/tail ~750
                 # = ~6630. 8000 is that number with a real margin.
                 # ⚠ The first attempt was 6000, chosen on a fake catalog with
                 # SHORT ids: it fit in 5986 of 6000 — fourteen characters — and with the
                 # realistic catalog it burst through at 6185. The bench caught it.
                 # Whoever changes `limit` in `_render_catalog_for_elder` changes
                 # this too: `test_elder_catalog_view [3]` and [4] go red if the
                 # two numbers come apart.
                 excerpt_chars=8000),
        DataSlot(key="env_models",
                 label="CURRENT WIRING (chains() — which env slot holds which model, now)",
                 verb=_c.VERB_CLOSES,
                 roles=("oracle_close",)),
    ),
)

# ── OUTPOST REPORT — a circle linked to a PROGRAM, not to a kingdom (dafare 273) ──
#
# The example of K2's bridge since it came back on 20/12/2026: the circle reads a
# report that Outpost left, and may close with orders for Outpost. Outpost is a
# LINK (circle_links.py, outpost_commands.py), declared in CIRCLE_LINKS — until
# an operator declares it, this entry is inert: its manifest does not resolve,
# nothing is shown, nothing is stamped, nothing is delivered.
#
# Three things have to be switched on by hand, and all three are explicit:
# CIRCLE_LINKS, Outpost's mailbox (OUTPOST_MAIL_DIR), and the box `outpost` with
# the target (`circle_king.py box create outpost --targets outpost`). The box is
# NOT seeded: a permission to send orders to a program is given, not inherited.
#
#   commands  two of Outpost's three. `flag` is left out on purpose: the refusal
#             of a command outside the whitelist is the thing this example shows.
#   payload_obbligatorio  without a report there is nothing to decide: the circle
#             stops at zero cost instead of paying three figures to say so.
OUTPOST_REPORT = CircleSpec(
    key="outpost_report",
    label="Outpost Report Review",
    formation=CIRCLE_ELDER,
    box="outpost",
    subject="Outpost report — read it and decide what Outpost should do next",
    manifest_ref="outpost",
    commands=("note", "task"),
    payload_obbligatorio=True,
    # 20/12 (dafare 273, step 3b) — THE TRIGGER. A report Outpost leaves in its slot opens this
    # circle (prince.ROUTES). The cooldown is not a comfort here, it is the ceiling: with both
    # halves of the bridge a linked program can answer every order with a report, and each round
    # of that ring is a paid circle. The Prince refuses a route whose circle has no cooldown.
    trigger_source="pyramid",
    trigger_batch=1,
    trigger_cooldown=OUTPOST_REPORT_COOLDOWN_S,
    trigger_max_wait=0.0,
    input_parts=(
        InputPart(key="outpost_report",
                  header="═══ OUTPOST REPORT — left by the linked program ═══",
                  required=True),
    ),
)

CATALOGO = {s.key: s for s in (RECRUIT, OUTPOST_REPORT)}


def spec(key: str) -> CircleSpec:
    """The spec of a pro circle, or KeyError with the list of those that exist."""
    try:
        return CATALOGO[key]
    except KeyError:
        raise KeyError(f"cerchio pro sconosciuto: {key!r}. "
                       f"Nel catalogo: {sorted(CATALOGO)}.") from None


def tabella() -> str:
    """`chi comanda cosa` (who commands what), reading the catalog instead of grepping.

    With thirty pro circles the question "who can dispatch, and toward where"
    must be answerable at a glance.

    07/08 (M2) — and with the triggers in the catalog, "WHO OPENS BY ITSELF, AND AT
    WHAT RHYTHM" is the same question, and without this column it would stay without
    an answer. The Garrison has a `tabella()` of its own, but it shows only the LIVE
    watches: it does not say which circles could have one and do not.
    """
    righe = ["CERCHI PRO — cerchio → box → bersaglio → comandi → chi puo' fermarlo → innesco",
             f"{'chiave':<14} {'formazione':<10} {'box':<12} {'bersaglio':<10} "
             f"{'comandi':<28} {'ferma':<12} {'archivio':<9} {'innesco':<22} "
             f"figure con voce propria"]
    for k in sorted(CATALOGO):
        s = CATALOGO[k]
        voci = ",".join(sorted(set(s.prompts) | {r for sl in s.slots for r in sl.roles})) or "—"
        # Derived from the spec, not duplicated: the whitelist lives ONLY in
        # `commands` (see lawyer.py), here it is read. `tutti` = None, that is
        # no restriction; a mute target commands nothing anyway.
        comandi = ("—" if s.manifest_ref is None
                   else "tutti" if s.commands is None
                   else ",".join(s.commands))
        # "Who can make this circle fail" must be answerable at a
        # glance like "who can dispatch": they are two permissions, and
        # they both live here.
        ferma = ",".join(s.convoca_guardia) or "—"
        arch  = s.archivio or "tower*"      # * = default, not declared
        # `—` and not an empty row: "this circle does not open by itself" is
        # information, and an empty cell reads as missing data.
        # `max_wait` appears ONLY if declared: at 0 it is off, and printing
        # "0s" next to a maximum wait would suggest "opens immediately", which is
        # the opposite. No default is invented here — the spec is read.
        if s.trigger_source is None:
            innesco = "—"
        else:
            innesco = f"{s.trigger_source} {s.trigger_batch}/{s.trigger_cooldown:g}s"
            if s.trigger_max_wait > 0:
                innesco += f" max{s.trigger_max_wait:g}s"
        righe.append(f"{k:<14} {s.formation:<10} {s.box:<12} "
                     f"{(s.manifest_ref or 'muto'):<10} {comandi:<28} "
                     f"{ferma:<12} {arch:<9} {innesco:<22} {voci}")
    return "\n".join(righe)
