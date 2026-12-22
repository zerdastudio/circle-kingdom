#!/usr/bin/env python3
"""
notary.py — the exit point of a circle, and nothing else.

⚠️ A K2 FILE, without the `circle_` prefix. It was called `circle_notary.py` until
06/08: the prefix made people believe in a K1 twin that does not exist and never
will (the exit point belongs to the circles, and the circles belong to K2). The
same warning as for `guardian.py` applies: here the prefix is not the compass, the
`FILE_K1` list in `test_no_scattered_paths.py` is.

What K1's `knight` does in the world of JOBS, this does in the world of
CIRCLES: a mandatory point downstream of the turns and upstream of the Tower, which the
pipeline does not leave without a verdict. (The Knight is the ANALOGY, not reuse: it lives
in the job pipeline.)

────────────────────────────────────────────────────────────────────────────
THE NOTARY DOES NOT DECIDE. THE CIRCUMSTANCES TELL IT.
────────────────────────────────────────────────────────────────────────────
It is a notary, not a judge: it does not weigh the merits (the Oracle and
the quality gate already do that) and it does not decide whether a circle went well. It
ATTESTS a completion state by reading the circumstance in which the execution ended:

    no exception             ->  completed
    CerchioVuoto             ->  failed, with the reason the exception carries
    CancelledError           ->  aborted     (shutdown: NOT a failure)
    any other                ->  failed, crash

That is why it is a CONTEXT MANAGER and not three methods you have to remember to
call. If the caller were the one saying "succeeded"/"failed", the caller would be
the one deciding and the Notary would be writing under dictation — and a single forgotten
branch would be enough for a circle to exit without a stamp. With `__aexit__` the
circumstance IS the execution: no path can lie and none can
forget to speak.

    async with notary.atto(req, tower=self.tower, archivio=...) as atto:
        ...
        atto.consuntivo(costo=..., turni=...)   # DATA, not a verdict

Corollary, and it closed a real hole: an early `return` inside the body
would exit as SUCCESS. The "Unknown session mode" branch of
`circle_dragon._run_session` did exactly this (it recorded the
failure on the Monk, then returned). Now it raises: a circumstance must be
readable, not deduced.

────────────────────────────────────────────────────────────────────────────
WHY THE FAIL-CLOSED LIVES HERE AND NOT IN THE TOWER
────────────────────────────────────────────────────────────────────────────
The Tower ONLY ARCHIVES, and it archives only failures. So the risk is not
"a failed one enters the Tower badly": it is "an empty one passes for a success and
never reaches the Tower", slipping in among the successes. That fork is UPSTREAM of the
Tower, and it is here. No circle declares itself succeeded on its own.

An outcome that was never recorded is NOT a success: it is `no_verdict`,
and it is archived as a failure. It is the only way for "without its
stamp there is no exit" to be a property and not a hope.

────────────────────────────────────────────────────────────────────────────
THE NOTARY DOES NOT ACQUIRE CLIENTS
────────────────────────────────────────────────────────────────────────────
It delivers and stops there. It does not read, does not trigger, has no read API: whoever
tomorrow wants to hold a reunion on the failures (§17) will read the TOWER, like any
other client. Losing the quality of being "an exit point and nothing else" would be
losing the only property that makes it useful.

It does not touch the Monk: session accounting stays where it is and is sound. The
Notary adds just one thing that does not exist today — that a circle's failure
ARRIVES in the Tower. The `session_failure` category existed, was
declared, and had NO writer (verified: the only live senders
were the Prince on `prince_dispatch`/`channel_failure` and the Dragon on
`budget_exceeded`). The Notary becomes its sender.

────────────────────────────────────────────────────────────────────────────
WHERE THE RECORD GOES — the catalog says so, not this file
────────────────────────────────────────────────────────────────────────────
`archivio` arrives ALREADY RESOLVED from the caller, which is the only one that knows which
pro circle is running. This file does not know what `recruit` is and must not
know: the day it is decided whether recruit failures stay out of the
Tower, or go through it and get moved, the decision will be one line in a
spec — not a change here.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Optional

logger = logging.getLogger("Kingdom2.Notary")


# ── OUTCOMES ──────────────────────────────────────────────────────────────────
# English, stable tokens: `completed`/`failed` are the same words with which the
# Monk writes `circle_sessions.status`, and that is no accident — a second
# vocabulary for the same thing is a divergence waiting to happen.
ESITO_OK       = "completed"
ESITO_KO       = "failed"
ESITO_ANNULLATO = "aborted"

# ── REASONS of the Notary's own ──────────────────────────────────────────────
# The ones for the empty case are carried by `CerchioVuoto` (guardian.MOTIVO_*). These two
# are born here, from the circumstance.
MOTIVO_CRASH       = "crash"
MOTIVO_SENZA_TIMBRO = "no_verdict"

# ── DESTINATIONS ──────────────────────────────────────────────────────────────
# CLOSED vocabulary, and the whitelist is read by `circle_pro.CircleSpec` to
# refuse at startup a spec that declares an invented destination.
#
#   "tower"  the failure goes into K2's Tower, category `session_failure`.
#            It is the default for everything, and it stays the default: an
#            automated job gone wrong is archived like any other failure,
#            in the category the Tower already knows.
#   "none"   the failure is not archived.
#
# It is NOT written here who uses what. A circle declares it in its own spec
# (`CircleSpec.archivio`), and a spec that does NOT declare it counts as "tower".
ARCHIVI = ("tower", "none")
ARCHIVIO_DEFAULT = "tower"

# The Tower category where a circle's failure lands. Not a new
# category: the one that already existed and that nobody wrote to.
CATEGORIA = "session_failure"


def risolvi_archivio(dichiarato: Optional[str]) -> str:
    """`None` (not declared) -> the default. An unknown value -> the default, with a log.

    Does not raise: a circle must not die because its destination is
    misspelled, and the default is the safe one (it gets archived). The wrong spec
    is refused by the catalog at startup, which is the right place to say so.
    """
    if dichiarato is None:
        return ARCHIVIO_DEFAULT
    if dichiarato not in ARCHIVI:
        logger.warning(f"[NOTARY] destinazione sconosciuta {dichiarato!r} — "
                       f"uso {ARCHIVIO_DEFAULT!r}. Ammesse: {list(ARCHIVI)}.")
        return ARCHIVIO_DEFAULT
    return dichiarato


def _testo(v: Any) -> str:
    """Whatever arrives, a string. Never `None`, never an integer.

    The identity fields of an act end up in three places that do NOT tolerate an
    unexpected type: a log f-string, a slice (`session_id[:8]`) and the Tower's
    slug. The exit point is the last place in the kingdom where you can
    discover that a field was `None`: there a `TypeError` does not fail a
    function, it REPLACES the circle's real exception inside `__aexit__` —
    that is, it erases the failure we were trying to record.
    (External audit R3-5. Today no live producer sends `None`; the
    coercion costs one call and removes the whole class.)

    This is not generic defensiveness: it is the same doctrine as `consuntivo()`, where
    an unreadable cost must not drag the turns away with it.
    """
    if v is None:
        return ""
    return v if isinstance(v, str) else str(v)


def _slug(box: str, cerchio: str, motivo: str) -> str:
    """`<box>-<cerchio>-<motivo>`, and the choice is deliberate.

    NOT the session_id. The Tower deduplicates by slug and raises `count`: with the
    session_id the same failure repeated forty times becomes forty
    folders, and the real question — "is the empty case recurring?", which points at the
    SCHEDULER instead of at a bug — is lost in the noise. With this slug it is
    one folder with `count: 40`.
    The session_id of the last occurrence stays inside `detail`: the transcript
    can still be found.
    """
    parti = [p for p in (box or "?", cerchio or "?", motivo or "?") if p]
    return "-".join(str(p).strip().replace(" ", "_") for p in parti)


class Atto:
    """A notarial act: it opens with the session, it closes with the verdict.

    It is not reusable and not concurrent: one act, one circle.
    """

    __slots__ = ("box", "cerchio", "session_id", "mode", "spec_key", "origin",
                 "archivio", "_tower", "_costo", "_turni", "esito", "motivo",
                 "da", "dettaglio", "consegnato")

    def __init__(self, *, box: str = "", cerchio: str = "", session_id: str = "",
                 mode: str = "", spec_key: str = "", origin: str = "",
                 archivio: Optional[str] = None, tower: Any = None):
        # `_testo` on EVERY identity field, and here because everything passes through here:
        # `atto()` reads with `getattr` from a request that this file does not
        # know, and a bench can build an `Atto` by hand. A single place in
        # which the shape becomes certain. (External audit R3-5.)
        self.box        = _testo(box)
        self.cerchio    = _testo(cerchio) or _testo(spec_key) or _testo(mode) or "?"
        self.session_id = _testo(session_id)
        self.mode       = _testo(mode)
        self.spec_key   = _testo(spec_key)
        self.origin     = _testo(origin)
        self.archivio   = risolvi_archivio(archivio)
        self._tower     = tower
        # None = NOT MEASURED, which is not the same thing as zero. A circle
        # stopped at the birth of an empty turn paid for that turn, but the
        # cost is not known at that point: writing 0.0 would be a convenient
        # lie. `verbale()` omits the item when it stays None, and the absence is
        # the right information.
        self._costo     = None
        self._turni     = 0
        # No outcome BEFORE closing. It is not None out of laziness: it is
        # the absence that, if it survives until the delivery, becomes
        # `no_verdict` — that is, the fail-closed.
        self.esito      = None
        self.motivo     = ""
        self.da         = ""
        self.dettaglio  = {}
        self.consegnato = False

    # ── DATA from the body, never a verdict ──────────────────────────────────
    def consuntivo(self, *, costo: float = 0.0, turni: int = 0) -> None:
        """How much it cost and how many turns ran. Numbers, not judgments.

        The Notary does not use them to decide anything — they end up in the record because
        whoever reads a failure wants to know whether it cost zero (stopped early)
        or three turns (stopped mid-run).
        """
        # TWO separate `try` blocks, not one. With only one, a malformed cost made
        # the assignment of the turns get skipped TOO — `consuntivo(costo="x",
        # turni=3)` left `_turni=0`. A method that is avowedly defensive but
        # defends halfway is worse than one that does not defend, because people count
        # on it. (External audit R2-10.)
        if costo is not None:
            try:
                self._costo = float(costo)
            except (TypeError, ValueError):
                pass
        try:
            self._turni = int(turni or 0)
        except (TypeError, ValueError):
            pass

    # ── THE CIRCUMSTANCE ─────────────────────────────────────────────────────
    def _trascrivi(self, exc: Optional[BaseException]) -> None:
        """Reads the circumstance. It is the only intelligence in this class."""
        if exc is None:
            self.esito, self.motivo, self.da = ESITO_OK, "", ""
            return
        if isinstance(exc, _cancellazione()):
            # Shutdown of the kingdom: the circle did not fail, it was
            # interrupted. Archiving it would fill the Tower at every restart with
            # noise that points to no failure. It is a THIRD outcome, not a
            # second exception to the fence: the only FAILURE that may not
            # reach the Tower remains the one the catalog declares.
            self.esito, self.motivo, self.da = ESITO_ANNULLATO, "shutdown", ""
            return
        motivo = getattr(exc, "motivo", None)
        if motivo:                                   # CerchioVuoto (o suo pari)
            self.esito  = ESITO_KO
            self.motivo = str(motivo)
            self.da     = str(getattr(exc, "da", "") or "")
            det = dict(getattr(exc, "dettaglio", None) or {})
            # THE NUMBERS OF A CIRCLE STOPPED MID-RUN. `consuntivo()` is called
            # only by the good path, so without these two lines the report
            # of a circle stopped at T2 said `turns: 0, cost_usd: 0.0` — and
            # the docstring above promised the opposite ("whoever reads a
            # failure wants to know whether it cost zero or three turns"). A
            # promise the code did not keep: found by retrying it, not by
            # rereading it. The Guardian puts them in the detail when it stops after
            # a turn; here they are collected, and they stay absent when it stopped
            # before spending — which is the right information.
            if det.get("turns_done") is not None:
                self.consuntivo(costo=det.pop("cost_usd", None),
                                turni=det.pop("turns_done", 0))
            self.dettaglio.update(det)
            return
        self.esito  = ESITO_KO
        self.motivo = MOTIVO_CRASH
        self.da     = ""
        self.dettaglio["error"] = f"{type(exc).__name__}: {exc}"[:400]

    # ── THE DELIVERY ─────────────────────────────────────────────────────────
    async def consegna(self) -> dict:
        """The stamp. Idempotent: calling it twice does not archive twice.

        NEVER RAISES, and from today the net covers the WHOLE body — not just the
        write to the Tower. Before, the `try/except BaseException` sat around
        the last line: `verbale()` and the two log lines were left uncovered, and
        a field of unexpected shape was enough for the exception to leave from in here
        inside a `finally` and replace the real one. The declared perimeter
        was wider than the written one: the same class as R2-10 — a
        defensive measure that defends halfway is worse than one that does not defend, because
        people count on it. (External audit R3-5.)

        The coercion in `__init__` removes the cause; this net removes the
        CLASS, that is, also the cause that will be born tomorrow.
        """
        try:
            return await self._consegna()
        except BaseException as e:                   # pragma: no cover
            # `BaseException` for the same reason as the inner net: inside
            # a `finally` NOTHING must be able to leave from here. The record is lost —
            # and it is a big failure, which is why it is ERROR and not WARNING — but the
            # circle keeps its real exception, which is the information that
            # cannot be reconstructed afterwards.
            logger.error(f"[NOTARY] guasto nel punto d'uscita "
                         f"({type(e).__name__}: {e}) — il verbale non e' stato "
                         f"prodotto, l'eccezione del cerchio prosegue intatta")
            return {"outcome": ESITO_KO, "reason": MOTIVO_CRASH,
                    "error": f"notary: {type(e).__name__}"}

    async def _consegna(self) -> dict:
        """The body of the delivery. It may raise: whoever calls it acts as the net."""
        if self.consegnato:
            return self.verbale()
        self.consegnato = True
        if self.esito is None:
            # NO VERDICT WAS RECORDED. It is not a success: it is a
            # path that exited without going through any readable circumstance —
            # exactly what this file exists to make impossible.
            self.esito  = ESITO_KO
            self.motivo = MOTIVO_SENZA_TIMBRO
        verbale = self.verbale()
        if self.esito != ESITO_KO:
            logger.info(f"[NOTARY] {self.cerchio} {self.session_id[:8]} -> "
                        f"{self.esito}")
            return verbale
        logger.warning(f"[NOTARY] {self.cerchio} {self.session_id[:8]} -> "
                       f"{self.esito} ({self.motivo}"
                       f"{', da=' + self.da if self.da else ''})")
        if self.archivio != "tower":
            logger.info(f"[NOTARY] {self.cerchio}: archivio={self.archivio!r} "
                        f"— non archiviato in Torre, per dichiarazione dello spec")
            return verbale
        if self._tower is None:
            logger.warning("[NOTARY] Torre non disponibile — fallimento non "
                           "archiviato (resta sul Monaco e nei log)")
            return verbale
        try:
            # `shield`: the write COMPLETES even if the task gets cancelled
            # while it is in flight. Without it, a failed circle that was archiving
            # at the instant of shutdown lost the record — a narrow
            # window (`_graceful_stop` drains 60 seconds before cancelling)
            # but a real one, and measured by an external audit (finding R4).
            await asyncio.shield(self._tower.report_failure(
                CATEGORIA, slug=_slug(self.box, self.cerchio, self.motivo),
                reason=self.motivo, detail=verbale))
        except asyncio.CancelledError:
            # `except Exception` did NOT catch it — CancelledError is not an
            # Exception — so it rose from inside a `finally` and REPLACED
            # the real exception that was propagating: exactly what the
            # docstring of this function promises never to do.
            # We do not re-raise it, and the reason is the one written there: a
            # failure in recording a failure must never propagate.
            # Nothing is lost — the shield has already made the record arrive,
            # the Monk already has the failed session, and the task is still
            # terminating anyway.
            logger.warning("[NOTARY] cancellazione durante l'archiviazione — "
                           "il record e' protetto da shield, l'eccezione "
                           "originale prosegue")
        except BaseException as e:                   # pragma: no cover
            # BaseException and not Exception, and for the same reason: inside a
            # `finally` NOTHING must be able to leave from here.
            logger.error(f"[NOTARY] archiviazione fallita: {e}")
        return verbale

    def verbale(self) -> dict:
        """The record. `dettaglio` is OPEN on purpose.

        When the shape of K1's `note` arrives, or a new counter from the
        side that produces the envelopes, consuming them will be ADDING a key in
        here — not rewriting the Notary.
        """
        d = {
            "session_id": self.session_id,
            "box":        self.box,
            "circle":     self.cerchio,
            "mode":       self.mode,
            "outcome":    self.esito,
            "reason":     self.motivo,
            "raised_by":  self.da,
            "origin":     self.origin,
            "turns":      self._turni,
            "at":         time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        if self._costo is not None:
            d["cost_usd"] = self._costo
        if self.spec_key:
            d["spec_key"] = self.spec_key
        # `setdefault`, not `update`: the canonical fields are NON-OVERWRITABLE.
        # The detail is open on purpose — it will take in K1's `note` and
        # future counters, that is, content of EXTERNAL ORIGIN — and with `update`
        # a key of the same name won over the outcome, reason and identity of the record:
        # a `dettaglio={"outcome": "completed"}` let into the Tower a
        # failure labeled as succeeded. Today no key collides, and
        # in fact this fix does not change a single byte of the current records —
        # but the pact was "open for the rest", not "open on the outcome as well".
        # (External audit, finding R3.)
        for k, v in self.dettaglio.items():
            d.setdefault(k, v)
        return d

    # ── context manager ──────────────────────────────────────────────────────
    async def __aenter__(self) -> "Atto":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        # THE PERIMETER IS THIS METHOD, not just `consegna()`. The promise
        # "a failure in recording a failure does not propagate" holds for
        # the whole exit point, and `_trascrivi` runs BEFORE the delivery:
        # a net that begins after it leaves exactly the stretch uncovered in
        # which someone else's exception is read. (External audit R3-5.)
        try:
            self._trascrivi(exc)
        except BaseException as e:                   # pragma: no cover
            logger.error(f"[NOTARY] circostanza illeggibile "
                         f"({type(e).__name__}: {e}) — registrata come crash")
            # A circumstance that cannot be read is NOT a success:
            # same doctrine as `no_verdict`. The record goes out anyway, so
            # the failure reaches the Tower instead of staying in a log.
            self.esito  = ESITO_KO
            self.motivo = MOTIVO_CRASH
            self.dettaglio["error"] = f"notary/_trascrivi: {type(e).__name__}"
        await self.consegna()
        return False        # does not swallow: the caller handles it as before


def _cancellazione():
    """The exceptions that mean "shutdown", not "failure"."""
    return (asyncio.CancelledError,)


def atto(req: Any = None, *, tower: Any = None, archivio: Optional[str] = None,
         **campi) -> Atto:
    """Opens an act. `req` is a CircleRequest (or anything that resembles one).

    The fields are read by attribute with `getattr`, not by type: the Notary does not
    import `circle_dragon` and does not know the shape of the request. Whoever
    calls it from a bench can pass the fields by name.
    """
    def leggi(nome, default=""):
        if nome in campi:
            return campi[nome]
        return getattr(req, nome, default) if req is not None else default

    return Atto(
        box        = leggi("circle_context"),
        cerchio    = campi.get("cerchio") or leggi("spec_key") or leggi("mode"),
        session_id = leggi("session_id"),
        mode       = leggi("mode"),
        spec_key   = leggi("spec_key"),
        origin     = leggi("origin"),
        archivio   = archivio,
        tower      = tower,
    )
