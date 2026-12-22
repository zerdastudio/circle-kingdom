#!/usr/bin/env python3
"""
guardian.py — is there anything to hold a reunion on?

⚠️ A K2 FILE, without the `circle_` prefix. In this tree the prefix means
"K2's circle machinery", and this file is that — but it was called
`circle_guard.py` until 06/08 and the name was changed for two reasons:
`guard` is too common a word (there is already `royalguard.py`, and half a dozen
benches end in `_guard.py`), and the prefix suggested a twin
of K1 that does NOT exist. Whoever reads the tree and uses the prefix to tell the kingdom
should know that here and in `notary.py` it does not work: the real classification is
the explicit list `FILE_K1` in `test_no_scattered_paths.py`.

ONE rule, read by SEVERAL gates at different moments — same shape as
`lawyer.py`, and for the same reason: if the definition of empty were written
twice there would exist a combination in which a circle is stopped by one
gate and not by the other, and the more insidious of the two cases is the one that
looks like a protection and is not.

Logic-only module: NO import from the kingdom, only stdlib.

⚠️ THE REASON FOR THIS PURITY CHANGED ON 06/08, and it must be written as it is
now and not as it was. Until that day it said: "it serves to let the twin
of K1 (the Hero, summoned with the job queue empty) import the same
definition without dragging K2 along". **That twin will not be built**: the
Guardian stays with K2 and the circles, by decision, not by postponement. A
justification that points to deleted work is worse than no
justification, because the next one reads it and builds on it.

The purity STAYS, with the reason that stands on its own: a rule that can be imported from
a bench without mounting half a kingdom is a rule that can be measured on its own,
and this module exists precisely so that the definition of empty lives in one place
only and is verifiable. If one day K1 wants it, it can take it — but it is not
a requirement anymore that anyone has to maintain.

The rule lives in one place only; the ARM that applies it is local to each
kingdom, because each kingdom has a different queue.

────────────────────────────────────────────────────────────────────────────
THREE LAYERS, ORDERED BY COST — a single outcome, `CerchioVuoto`
────────────────────────────────────────────────────────────────────────────

  A · STRUCTURE   `controlla()`            Python, free, before turn 1.
                                            Queue at zero, no order, None,
                                            empty list. The emptiness of the FORM.

  B · FACT        `controlla_attivita()`   Python, free, before turn 1.
      DECLARED                              Whoever produces the envelope KNOWS already if
                                            in the kingdom something happened: if it
                                            declares it in counters, here it
                                            is read. The emptiness of MEANING,
                                            decided without paying a model.

  C1 · OUTPUT      `controlla_uscita()`    AT THE BIRTH OF EVERY TURN.
                                            Arm: CircleTurn.__post_init__,
                                            in one place only.
  C2 · SUMMONS     `controlla_turno()`     After the turn, at the call points
                                            (needs `cerchio` and `autorizzati`).
                                            Two different things, kept separate
                                            on purpose:
                                            C1 is a FACT and needs
                                                nothing: that is why it sits at the
                                                choke point;
                                            C2 is a PERMISSION and needs the
                                                catalog: that is why it stays at the
                                                call points.
                                            Keeping them together kept the fact
                                            hostage to the permission — and it cost
                                            an arm copied twelve times.

MEASURED ON 05/08. A working draft (`GUARD_notary_note.md`, §2 —
DELETED on 06/08 and cited here only because this measurement was born to
refute it) claimed that the window "emptiness that surfaces once the Oracle has already started"
did not exist: if the problem is there at the start of the work, the flag goes up first.
It is FALSE, and the proof is below and not in the document. A Smuggler that
returns `content=""` — provider refusal, truncation, degraded fallback —
reproduces it in three ways, and in all three the circle ran all the way through:

    kid  empty -> 3 turns, the Elder enriches nothing, the Oracle decides
    elder empty -> 3 turns, the Oracle closes on a critique with no answer
    oracle_close empty -> 3 turns, verdict "", session COMPLETED,
                          transcript saved, and the Muse compresses it

The last is the worst: a circle with no verdict recorded as successful.
The window exists, and it is closed here — deterministic and free, because it is the
SAME `vuoto()` of layer A applied to the turn instead of the queue.

CORRECTED IN THE AFTERNOON OF 05/08, BY AN EXTERNAL AUDIT. The first draft
put this check at the TWELVE points where the runners append a turn, and
missed one: `t_open` of the Main Circle. An empty `oracle_open` made us pay
four turns and save the transcript. The lesson was not "one line was missing":
it was that the RULE lived in one place but THE ARM WAS COPIED BY HAND —
and an arm copied twelve times gets forgotten the thirteenth time.
Now the arm sits at the birth of the turn, and what matters most is that
THE WAY OF GETTING IT WRONG HAS CHANGED: forgetting about it means being PROTECTED.
To lose the check you have to write `ausiliario=True`, which gets noticed in
review.

Why three and not one: the case that motivated this file is NOT an empty
payload. It is the Journal of a stopped kingdom — twenty-one well-formed lines, 653
characters, that SAY that nothing happened ("(nessun editto)",
"(nessuna indicazione)", "(nessun dato)", "(silenzio)"). Layer A does not
see it and must not see it: there the emptiness is not in the shape.

────────────────────────────────────────────────────────────────────────────
THE BOUNDARY — and it is not crossed
────────────────────────────────────────────────────────────────────────────
The Guardian answers ONE question: is there anything to hold a reunion on?
Text that is present, substantial and WRONG is not its business: that is the
job of the Kid, which attacks the premise, and it stays the Kid's. No heuristic,
no length threshold, no regex on the prose.

Mode 2 (the triad that declares a circle failed for a problem that is NOT
emptiness) is layer C with a different `motivo`: same marker, same
outcome, same Notary downstream. What will be added is the vocabulary, not the
road.

────────────────────────────────────────────────────────────────────────────
LANGUAGE
────────────────────────────────────────────────────────────────────────────
Code in Italian like `lawyer.py`, which is the sibling of this file.
The REASONS are English, stable tokens: they end up in the Tower's record, and
one day a circle reads that record (the k2_tower, §17) — that is, it is data
that goes into a prompt, and there the kingdom speaks English.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Iterable, Mapping, Optional

logger = logging.getLogger("Kingdom2.Guard")


# ── THE VOCABULARY OF REASONS ─────────────────────────────────────────────────
# English, stable tokens that travel all the way to the `reason` of the Tower record.
# Adding one is additive; RENAMING one breaks the deduplication by slug of
# every failure already archived — so they are not renamed.
MOTIVO_STRUTTURA = "empty_input"    # layer A — the shape is empty
MOTIVO_INATTIVO  = "no_activity"    # layer B — the producer declares zero
MOTIVO_SOSTANZA  = "no_substance"   # layer C — a figure finds nothing
# The emptiness born INSIDE the circle: a figure spoke and said
# nothing. A third investigation queue, distinct from the other two — recurring emptiness
# points to the SCHEDULER, a crash points to a BUG, an empty turn points to the
# MODEL or the provider (refusal, truncation, degraded fallback that answers
# the empty string).
MOTIVO_TURNO_VUOTO = "empty_turn"

# Who raised the flag. "guard" = Python; otherwise the role key
# of the figure that raised it ('kid', 'elder', 'oracle_close', ...).
DA_GUARDIA = "guard"


class CerchioVuoto(Exception):
    """The circle has nothing to hold a reunion on. Raised BEFORE spending.

    It is not caught in here and it is not caught by the runners: it rises to
    the exit point, where the Notary reads it as a CIRCUMSTANCE. It is the same
    path that `run_training_circle` already uses for the payload that is too long —
    "Raised BEFORE any call: an order that cannot be
    served in full must not cost a cent. Inside the daemon it does not
    kill anything: circle_dragon._run_session catches it, the Monk records the
    session as failed with this reason."

    It carries three things, and they are the three that the Notary transcribes without
    interpreting:
      motivo     stable English token (MOTIVO_*)
      da         who raised the flag ('guard' or a role key)
      dettaglio  open dictionary — what is needed to understand AFTERWARDS, never to
                 decide NOW. Open on purpose: when the shape of
                 K1's `note` arrives, or a new counter on the K1 side,
                 consuming it will be ADDING a key in here, not
                 rewriting anything.
    """

    def __init__(self, motivo: str, *, cerchio: str = "",
                 da: str = DA_GUARDIA, dettaglio: Optional[dict] = None,
                 messaggio: str = ""):
        self.motivo    = motivo
        self.cerchio   = cerchio
        self.da        = da
        self.dettaglio = dict(dettaglio or {})
        super().__init__(messaggio or self._messaggio_standard())

    def _messaggio_standard(self) -> str:
        dove = f" [{self.cerchio}]" if self.cerchio else ""
        return (f"cerchio fermato prima di partire{dove}: {self.motivo} "
                f"(da={self.da})")


# ══ LAYER A — THE STRUCTURE ═══════════════════════════════════════════════════

def vuoto(v: Any) -> bool:
    """STRUCTURAL emptiness. The primitive on which everything else rests.

        None                      -> empty
        string without substance  -> empty  (strip(): " \\n " is not data)
        empty list/tuple/dict/set -> empty
        anything else             -> NOT empty

    The last line is a choice, not an oversight: an object that is
    neither text nor collection IS something, and establishing whether that something is worth
    a reunion is not a structural judgment. Whoever narrows it here must
    prove the hole it closes, not imagine it.
    """
    if v is None:
        return True
    if isinstance(v, str):
        return not v.strip()
    if isinstance(v, (list, tuple, dict, set, frozenset)):
        return len(v) == 0
    return False


def controlla(*, cerchio: str = "", da: str = DA_GUARDIA, **fonti) -> None:
    """Raises if EVERY declared source is empty. One non-empty source is enough not to raise.

    "At least one source" and not "all full", and the difference keeps alive two
    legitimate modes that the project already has:
      - the Elder Circle `memory-only` (subject yes, payload no — its
        docstring declares it: payload='yes'/'memory-only');
      - the Main Circle with the subject only, which is the NORMAL case.

    Calling it with no source is a mistake of whoever writes the call, not an empty
    circle: `all([])` is True and would stop everything silently. Same philosophy
    as the mandatory verb of `_data_block` — a helper that does not let itself be
    called wrongly is what makes the rule survive being copied.
    """
    if not fonti:
        raise ValueError(
            "guardian.controlla() chiamata senza nessuna fonte: non e' un "
            "cerchio vuoto, e' una chiamata sbagliata. Dichiara cosa deve "
            "avere sostanza, per nome — controlla(cerchio=..., subject=..., "
            "content=...).")
    stato = {k: vuoto(v) for k, v in fonti.items()}
    if all(stato.values()):
        raise CerchioVuoto(
            MOTIVO_STRUTTURA, cerchio=cerchio, da=da,
            dettaglio={"fonti_vuote": sorted(stato)},
            messaggio=(
                f"[{cerchio or 'circle'}] nessuna fonte ha sostanza: "
                f"{sorted(stato)} — tutte vuote. Il cerchio girerebbe a vuoto "
                f"producendo un artefatto che sembra buono, e la Musa lo "
                f"comprimerebbe pagando i token una seconda volta."))


# ══ LAYER B — THE DECLARED FACT ═══════════════════════════════════════════════

def inattivo(attivita: Any) -> bool:
    """Does the producer of the envelope declare that nothing happened?

    `attivita` is a map of COUNTERS. True if there is at least one and they are
    ALL numbers equal to zero.

    Why counters and not prose: K1's Journal already knows that the kingdom is
    stopped — `charter()` empty, `all_directives()` empty, `numbers` empty,
    `voices` empty, `read_codex_log()` at zero lines — and then throws the fact away
    by rendering it in Italian ("(nessun editto)"). Rebuilding it from K2 by grepping
    those strings would mean that the day someone rewrites a
    parenthesis in `journal.py` the Guardian disarms itself WITH NO SYMPTOM. It is
    the class of failure that this project has already paid for twice (the
    Tower's fallback read at import, `GLOBAL_FALLBACK_API_KEY` read by
    a reader that was not a tier). The fact is declared, not deduced.
    [21/08 — that key is today called `DEEPSEEK_API_KEY`. The old name
    stays here because this line tells of a HISTORICAL defect: at the time of the
    facts it was called that. It is not a reader, it is a tombstone.]

    FAIL-OPEN on everything that is not a counter: map missing, empty, or
    with a non-numeric value -> False, and it degrades to layer C. A fact
    that we cannot read is not a fact we can use to stop.

    Declared compromise: a map with a single unknown key at zero
    ({"foo": 0}) triggers layer B. It is accepted because the Tower record
    carries the dictionary inside `dettaglio`, so the case is diagnosed
    at a glance instead of remaining a mystery — and the shape of the map
    is decided by a single producer, declared in the handover.
    """
    if not isinstance(attivita, Mapping) or not attivita:
        return False
    for v in attivita.values():
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False        # we cannot read it -> we do not decide
        if v != 0:
            return False
    return True


def controlla_attivita(attivita: Any, *, cerchio: str = "",
                       da: str = DA_GUARDIA) -> None:
    """Raises if the producer declares zero activity. Free, exact."""
    if inattivo(attivita):
        raise CerchioVuoto(
            MOTIVO_INATTIVO, cerchio=cerchio, da=da,
            dettaglio={"attivita": dict(attivita)},
            messaggio=(
                f"[{cerchio or 'circle'}] il produttore dichiara zero "
                f"attivita' su tutti i contatori ({dict(attivita)}): nel regno "
                f"non e' successo niente in questo periodo. Non c'e' materia "
                f"per una riunione — un verdetto qui sarebbe inventato."))


# ══ LAYER C — THE SUMMONS OF THE TRIAD ════════════════════════════════════════

# The MARKER. It is not a new field invented for the occasion: it is the same
# shape the project already uses and already machine-parses — `CONFIDENCE:
# [0.0-1.0]` of the Oracle, `**THE CRITICAL FLAW: ...**` of the Kid. A closed
# question, a vocabulary of two words, no prose to mine.
#
# THE FIGURE DOES NOT CALL A FUNCTION THAT STOPS. It writes a line in its own
# text; the code reads it and decides. The difference is not one of style: a role
# LLM that dispatched would violate the invariant that `lawyer.py` exists to
# defend. The judgment of substance is given by whoever is qualified to give it (the Kid,
# whose job is to attack the premise); the decision to STOP is taken by
# Python. Two separate natures, as for structural emptiness.
MARCATORE = "SUBSTANCE:"
PRESENTE  = "PRESENT"
ASSENTE   = "ABSENT"

# ── WHAT IS READ, AND WHAT IS NOT ───────────────────────────────────────────
# TOLERATED, because it is the same thing said by a model that formats in
# markdown: bold before the marker (`**SUBSTANCE: ABSENT**`), bold
# AROUND THE VALUE (`SUBSTANCE: **ABSENT**`), italics without a space
# (`*SUBSTANCE: ABSENT*`), lowercase, CRLF, spaces around the colon.
#   (Bold on the value was NOT read until 05/08: the summons
#    disarmed itself silently, which is the worst failure for a protection.
#    External audit R5.)
#
# EXCLUDED, because they are the ways in which a model QUOTES: markdown has four
# canonical ones, and all four are needed or the sentence "the forms of quotation are not
# read" is only half true.
#   blockquote  `> `      excluded by the anchoring at the start of the line
#   list        `- `      same  ·  `* ` NO: it was swallowed by the `\**` of bold
#   fence       ``` ```   NO: they were read, and it is the MOST common way
#               ~~~       NO: it was read — CommonMark has TWO spellings of fence
#   indented    4 spaces  NO: they were read
#               TAB       NO: it was read — in CommonMark the TAB IS indentation
# The last three were inside the perimeter that this comment already declared
# protected, and it was not (external audit R2-3, R2-4). The direction of the failure was the
# worse of the two possible ones: not a silent disarming but FRIENDLY FIRE — a
# figure that closes properly and then attaches the piece of Journal with the echo made
# a healthy circle fail, that is exactly the risk "the Kid that shoots too much".
# The tilde and the TAB are the SAME class, found one round later (audit R3-2,
# R3-3): the comment said "the four forms", the code knew one
# spelling out of two. The lesson is not "two lines were missing": it is that the perimeter
# of a protection must be written against the STANDARD, not against the examples that
# have been seen — that is why below the spellings are in `_FENCE` and
# the indentation goes through `expandtabs`, that is, through the CommonMark rule.
#
# The direction of these exclusions is fail-open (less is read, the circle
# lives), which is the same one the design already accepts: "the absence of the line
# counts as PRESENT". They do not widen the attack surface by a millimeter.
# The REAL LIMIT remains and cannot be closed from here: an echo on a BARE LINE after
# the closing wins, because from inside one cannot tell "the last line of the
# figure" from "the last line of the text". The garrison is the constraint in the prompt, and
# the bench has a check that DECLARES it instead of half defending it.
_INDENTO_CODICE = 4          # CommonMark: 4 spaces open a code block
_FENCE = ("```", "~~~")      # CommonMark: TWO spellings, and only the same one closes
_RE_MARCATORE = re.compile(
    # (?![*_][^\S\n]) — a delimiter FOLLOWED BY A SPACE is never emphasis
    # (CommonMark: an opening cannot have a space after it). For the asterisk it is
    # also a bullet, and that is the case that bites: `[*_]*` alone would eat it
    # and read `* SUBSTANCE: ABSENT`.
    #
    # `[*_]` and not `\*`: the underscore is the OTHER canonical HALF of the emphasis of
    # CommonMark, and models use it. Until 06/08 `_SUBSTANCE: ABSENT_` and
    # `SUBSTANCE: __ABSENT__` were NOT read — that is, an authorized figure
    # that declared the absence with the wrong spelling stopped nothing and
    # nobody noticed: the same silent disarming as R5, which is the
    # worst direction for a protection. (External audit R3-1.)
    #
    # `[*_]*(?![A-Za-z0-9_])` and not `\b` at the end: `_` IS a
    # word character, so `\b` did NOT fire between `ABSENT` and its closing `_` — the
    # value in italics stayed unreadable even after widening everything else.
    # The emphasis closing is CONSUMED and then it is required that after it there is
    # neither letter nor digit nor underscore: that way `__ABSENT__` is read and the
    # vocabulary stays rigid EXACTLY as before — `ABSENTLY`,
    # `ABSENT2` and `ABSENT_FOO` are not read, and the bench has a vector for
    # each. (A bare `(?![A-Za-z0-9])` would have sufficed for the finding, but
    # would have let `ABSENT_FOO` through: widening the SPELLING must not
    # widen the WORDS, or the finding closes by opening another.)
    r"^[^\S\n]*(?![*_][^\S\n])[*_]*[^\S\n]*SUBSTANCE[^\S\n]*:[^\S\n]*[*_]*"
    r"[^\S\n]*(PRESENT|ABSENT)[*_]*(?![A-Za-z0-9_])",
    re.IGNORECASE | re.MULTILINE)


def _righe_leggibili(testo: str) -> str:
    """Removes the lines that in markdown are a QUOTATION, not the figure's own speech.

    Two constructs that the start-of-line anchoring does not cover, each with its
    TWO spellings — and there are two, not one, because that is what CommonMark says:
      - inside a fence ``` ``` or ~~~   (opening at the start of a line)
      - indented by 4 columns: 4 spaces or a TAB

    A fence closes only with the SAME delimiter that opened it: a
    `~~~` inside a backtick fence is content, not a closing. Keeping a single
    boolean would have made it close, and the direction of the error would
    have been the bad one (more is read -> friendly fire).

    THE FAST PATH MUST COVER EVERYTHING THAT THE LOOP COVERS, or it is a hole.
    Until 06/08 it exited on `"\\n "`, which does not see the indentation of the FIRST
    line: a text whose first line was indented by four spaces skipped the
    filter and was READ, while the same line in second position was
    excluded. A small inconsistency and in the fail-closed direction, but a filter with
    an unwritten exception is a filter that someone one day reads wrong.
    (External audit R3-4; the missing spellings are R3-2 and R3-3.)

    Worst case, and it must be said: an UNCLOSED fence injected and repeated before
    the closing puts the real marker "inside" too, and the reading
    disarms itself. It is fail-open — the circle lives — that is, the direction that this
    design explicitly accepts. It tightens the friendly fire without widening
    the attack.
    """
    if not isinstance(testo, str):
        return testo
    if ("`" not in testo and "~" not in testo and "\t" not in testo
            and not testo.startswith(" ") and "\n " not in testo):
        return testo
    fuori, apertura = [], None
    for riga in testo.splitlines():
        spoglia = riga.lstrip()
        marca = next((f for f in _FENCE if spoglia.startswith(f)), None)
        if marca and apertura in (None, marca):
            apertura = None if apertura else marca
            continue
        if apertura:
            continue
        # `expandtabs` and not a `startswith("\t")`: in CommonMark the TAB takes you
        # to the next tab stop, so even `"  \t"` makes four
        # columns. The rule is "four columns", not "four spaces".
        if riga.expandtabs(_INDENTO_CODICE)[:_INDENTO_CODICE] == " " * _INDENTO_CODICE:
            continue
        fuori.append(riga)
    return "\n".join(fuori)


def leggi_marcatore(testo: str) -> Optional[str]:
    """PRESENT / ABSENT / None (the line is not there).

    The LAST occurrence is taken, and the reason is security, not
    convenience. A circle's payload is UNTRUSTED EXTERNAL DATA (it arrives
    fenced, see circle_hound.fence_scout) and the figure that reads it is
    instructed to QUOTE what it attacks. A payload that contained the line
    could therefore have it repeated inside the turn. Reading the last one
    corresponds to "close with", which is what the prompt asks for, and makes
    an echo in the middle of the text harmless.

    The reverse — a payload that injects `SUBSTANCE: PRESENT` so as NOT to be
    stopped — opens nothing new: the absence of the line already counts as
    PRESENT (see `controlla_turno`).

    Tolerant on shape (spaces, emphasis in BOTH CommonMark spellings
    — asterisk and underscore — uppercase), rigid on vocabulary: two words,
    no third. `ABSENTLY` is not `ABSENT`.
    """
    if not isinstance(testo, str) or not testo:
        return None
    trovate = _RE_MARCATORE.findall(_righe_leggibili(testo))
    if not trovate:
        return None
    return trovate[-1].upper()


def leggi_permesso_numerico(testo: str, nome: str) -> Optional[int]:
    """Reads `NOME: <intero>` from a model turn. None = the line is not there.

    Sibling of `leggi_marcatore`, and it lives here for the same reason: it is the
    same question — *"how to read a marker from a text that an untrusted material
    may have influenced"* — and a single answer does not diverge.
    It reuses `_righe_leggibili`, so the four forms of markdown quotation
    are excluded identically to there.

    ⚠️ BUT THE CHOICE RULE IS THE OPPOSITE, AND IT IS NOT A WHIM.
    `leggi_marcatore` takes the LAST occurrence. There it works because an echo
    that wins makes the circle fail: **fail-closed**, a healthy session dies,
    a visible nuisance in the Tower. Here the marker is a PERMISSION — how many
    candidates the guard figure approved — and an echo that wins opens the
    turn that WRITES to memory: **fail-open**, and it stays there for months.

    So here the **MINIMUM** of the anchored occurrences is taken. A material
    that injects `APPROVED: 9` gets nothing, because the true zero is
    smaller. One that injects `APPROVED: 0` while the guard approved
    five costs a round to redo — which is the right direction in which to err.
    With anchoring at the start of the line, an echo *inside a sentence* does not count
    at all; the minimum covers the worst case, the echo **on a bare line**, which on
    untrusted material is the easier of the two to provoke.

    (Audit R4-1, 06/08. The case "the marker is MISSING" had been closed the day
    before; the case "there is a false one higher up" had stayed open. Every
    marker read from a model text has THREE cases, not two: missing, present,
    more than one — and the third is the one the material controls.)
    """
    if not isinstance(testo, str) or not testo or not nome:
        return None
    schema = re.compile(
        r"^[^\S\n]*(?![*_][^\S\n])[*_]*[^\S\n]*" + re.escape(nome)
        + r"[^\S\n]*:[^\S\n]*[*_]*[^\S\n]*(\d+)[*_]*(?![A-Za-z0-9_])",
        re.IGNORECASE | re.MULTILINE)
    trovati = schema.findall(_righe_leggibili(testo))
    if not trovati:
        return None
    return min(int(x) for x in trovati)


def _consuntivo(sessione: Any) -> dict:
    """How many turns and how much cost are ALREADY inside this session.

    It serves the Notary's record: a circle stopped BEFORE starting and one
    stopped after two turns are two different failures, and whoever reads the Tower must
    be able to tell them apart without opening a transcript. Without this, the report
    said `turns: 0, cost_usd: 0.0` even for a circle that had paid for two
    figures — that is, the Notary's docstring promised something that the code
    did not do (found by retrying it, 05/08).

    DUCK-TYPED and defensive: this module does not know `CircleSession`. It is no
    longer for the K1 twin (deleted on 06/08) but for a reason that
    stands on its own: a function that accepts any object with `turns` can be
    measured from a bench with three lines of fakes, instead of assembling a
    real session. Duck-typing here is testability, not compatibility.
    """
    turni = getattr(sessione, "turns", None)
    if turni is None:
        return {}
    try:
        # The AUXILIARY turns are not counted: the Consul's brief is a turn
        # paid for but it is not a seat at the debate, and including it made
        # "stopped at T2" read as 3. The cost, instead, counts them ALL, because the
        # money spent is spent. (External audit, §5 — made possible at
        # zero cost by `CircleTurn.ausiliario`, which already existed.)
        return {"turns_done": sum(1 for t in turni
                                  if not getattr(t, "ausiliario", False)),
                "cost_usd": round(sum(float(getattr(t, "cost_usd", 0.0) or 0.0)
                                      for t in turni), 6)}
    except Exception:
        return {}


def puo_convocare(ruolo: str, autorizzati: Optional[Iterable[str]] = ()) -> bool:
    """Can this figure make this circle fail?

    FAIL-CLOSED: the default is "none". A figure summons the Guardian only
    if the CATALOG wrote it (`CircleSpec.convoca_guardia`) — not because a
    prompt taught it. The power to stop is a permission, and the
    permissions of this kingdom live in the catalog together with `commands`, not
    inside the text that the figure reads.
    """
    return bool(autorizzati) and ruolo in set(autorizzati)


def controlla_uscita(testo: Any, *, ruolo: str = "", turno: int = 0,
                     etichetta: str = "") -> None:
    """THE RULE: a figure that spoke and said nothing.

    It lives here because the definition of empty lives here — and it is literally the
    SAME `vuoto()` of layer A, applied to the output instead of the queue.
    The ARM, in K2, lives in one place only: `CircleTurn.__post_init__`, that is
    the birth of the turn. Not at the call points: an arm copied twelve
    times gets forgotten the thirteenth, and it happened (external audit R1).

    Separate from `controlla_turno` on purpose. That one needs `cerchio` and
    `autorizzati` — things that do not exist at the moment a turn is born —
    and it concerns a PERMISSION. This one concerns a FACT, needs nothing,
    and for that reason can sit at the choke point. Keeping them together meant
    keeping the fact hostage to the permission.

    MIND the reason why this check exists even though the Smuggler
    already refuses empty answers — and the reason CHANGED on 06/08, so
    it must be read in the new form.

    Until then: the Smuggler's condition was `if not content`, without
    `.strip()`, and an answer of only spaces got past the chain of fallbacks and
    reached the circle. That hole is CLOSED in the two twins (§36quinquies), and
    on `"  \n"` the Smuggler and the Guardian now agree.

    The two checks stay two all the same, and not out of prudence: the Smuggler
    looks at what comes back from a provider, this one looks at what reaches a figure.
    An empty turn can be born INSIDE the circle without going through any
    chain — and only this one catches that.
    """
    if not vuoto(testo):
        return
    # WHY `etichetta` IS NEEDED, and why `da` stays the figure.
    # Here `ruolo` is the FIGURE (`CircleTurn.figure`, that is `role.split("_")[0]`):
    # `oracle` both for the opening and for the closing of the Main, `elder` both for
    # the opening and for the enrichment. Without anything else, `raised_by` said the
    # same thing for an emptiness at T1 and one at T4 (external audit R2-6).
    # `da` does NOT become the role key, and it is a choice: it is the same
    # vocabulary as the Monk's `error_figure`, and two vocabularies for the same
    # column would be a divergence waiting to happen. Telling them apart is left to
    # the turn's header, which the turn already knows — so the correction goes
    # through the choke point and is not copied at the call points.
    dett = {"ruolo": ruolo, "turn_number": turno,
            "turns_done": max(0, (turno or 1) - 1)}
    if etichetta:
        dett["header"] = etichetta
    raise CerchioVuoto(
        MOTIVO_TURNO_VUOTO, da=(ruolo or "?"),
        dettaglio=dett,
        messaggio=(
            f"turno {turno} ({ruolo}) prodotto vuoto: la figura ha parlato e "
            f"non ha detto niente. Il turno successivo ragionerebbe sul nulla, "
            f"e una chiusura muta verrebbe salvata come cerchio riuscito e "
            f"compressa dalla Musa. Punta al modello, non alla coda."))


def controlla_turno(testo: str, *, ruolo: str, cerchio: str = "",
                    autorizzati: Optional[Iterable[str]] = (),
                    sessione: Any = None,
                    motivo: str = MOTIVO_SOSTANZA) -> None:
    """THE SUMMONS: the figure, if authorized, declares that there was no subject matter.

    ── 1. THE FIGURE SPOKE AND SAID NOTHING ──────────────────────────────────
    It holds for EVERY role, authorized or not, and comes FIRST: it is not a permission,
    it is a fact. A figure that returns the empty string leaves the next
    turn to reason about nothing, and the closing to produce a verdict on a
    debate that did not take place. If it is the closing that stays silent, the circle
    would be saved as `completed` with `oracle_verdict = ""`, the transcript
    would end up on disk and the Muse would compress it — that is exactly the
    false positive that this chain exists to prevent, but born INSIDE the
    circle instead of upstream.

    It is not a new rule: it is the same `vuoto()` of layer A applied to the
    TURN instead of the queue. One definition, three reading points.

    An empty turn points to the MODEL (provider refusal, truncation,
    degraded fallback), not to the scheduler and not to a bug of ours: a third
    investigation queue, and for that reason it has a `reason` of its own.

    ── 2. THE SUMMONS, if the catalog authorizes it ──────────────────────────

    THE ASYMMETRY THAT HOLDS THE THING UP — declared here because it is the
    delicate point of the whole file:

      authorization    FAIL-CLOSED  nobody stops unless the catalog says so.
      absence          FAIL-OPEN    an authorized figure that does NOT emit the
                                    line does not kill the circle.

    The opposite would mean that the day a prompt is touched up
    without knowing about this file, EVERY circle dies. That failure is not paid for in
    production: the prompt<->catalog drift is caught by the bench, with a
    static check (every role in `convoca_guardia` must have the instruction in its own
    prompt, and no prompt must teach it to an unauthorized role).

    It costs almost zero when it is not needed: the emptiness check is a `strip()`,
    and whoever is not authorized exits before looking for the marker.

    `sessione` (optional, duck-typed) serves only the RECORD: how many turns
    had already been paid for when it stopped. It enters no
    decision.
    """
    # The check for the EMPTY turn is not here: it is `controlla_uscita`, and in K2 its
    # arm sits at the birth of the turn. Duplicating it here too would give two
    # copies of the same rule on twelve hand-copied points — that is the thing
    # that produced the hole that this separation closes.
    # The order is that of cost: first the permission (an `in` on a small
    # set), then the reading, and the tally ONLY when it is really needed, that is
    # in the record. It used to run first, and whoever is not authorized — that is the
    # near totality of the calls — paid a loop over all the turns of the
    # session only to throw it away a line later. Cosmetic, but this function sits
    # on every turn of every circle. (Remark of external audit R3.)
    if not puo_convocare(ruolo, autorizzati):
        return
    if leggi_marcatore(testo) != ASSENTE:
        return
    consuntivo = _consuntivo(sessione)
    raise CerchioVuoto(
        motivo, cerchio=cerchio, da=ruolo,
        dettaglio={"marcatore": ASSENTE, "ruolo": ruolo, **consuntivo},
        messaggio=(
            f"[{cerchio or 'circle'}] {ruolo} ha dichiarato "
            f"`{MARCATORE} {ASSENTE}`: ha letto e non ha trovato materia. "
            f"Il cerchio si ferma qui invece di pagare i turni successivi per "
            f"un verdetto che sarebbe inventato."))
