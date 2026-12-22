"""
recruit_catalog_store.py — K2 keeps the recruit catalog (the snapshot of the models
available, produced by the recruiter on the Princess) in TWO copies: current +
previous.

Last-wins: a new catalog makes the current one step down to previous. The recruit
circle reads the CURRENT one; if it is unreadable or missing, it falls back to the PREVIOUS
(made shortly before, still valid) — but it does not read it unless needed. The diff (what
changed) is computed by comparing the two, on request.

COMPLETE snapshots: each catalog is the entire list of the models of that round, so
'current' is always the last whole snapshot — no per-model accumulation, no
tombstone logic (that was needed by the old row-based store). Atomic write
(tmp + os.replace), stdlib only.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger("Circle.RecruitCatalog")


def _key(m: Dict[str, Any]):
    return (m.get("provider", ""), m.get("model_id", ""))


def catalog_diff(old: List[Dict[str, Any]], new: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compares two COMPLETE catalogs (lists of model dicts) by
    (provider, model_id). Same vocabulary as the recruiter's diff:
    new / removed / price_changed / newly_deprecated."""
    om = {_key(m): m for m in (old or [])}
    nm = {_key(m): m for m in (new or [])}
    res: Dict[str, Any] = {"new": [], "removed": [], "price_changed": [], "newly_deprecated": []}
    for k, m in nm.items():
        o = om.get(k)
        if o is None:
            res["new"].append(m)
            continue
        if (o.get("price_in") != m.get("price_in")) or (o.get("price_out") != m.get("price_out")):
            res["price_changed"].append({
                "provider": m.get("provider"), "model_id": m.get("model_id"),
                "old_in": o.get("price_in"), "new_in": m.get("price_in"),
                "old_out": o.get("price_out"), "new_out": m.get("price_out"),
            })
        if m.get("deprecated") and not o.get("deprecated"):
            res["newly_deprecated"].append(m)
    for k, m in om.items():
        if k not in nm:
            res["removed"].append(m)
    return res


class CatalogStore:
    def __init__(self, base_dir: str, orologio: Callable[[], float] = time.time):
        # L5 (audit) — injectable clock, like `Inspector(orologio=...)`:
        # without it, aging can only be proven on hand-written
        # documents, and the one thing that matters in §5 — that a carried-over slice
        # becomes old FOR REAL, on the real store — stays outside the benches.
        self._ora = orologio
        self.base_dir = base_dir
        os.makedirs(base_dir, exist_ok=True)
        logger.info(f"[RECRUIT_CATALOG] Pronto. Dir: {base_dir}")

    def _p(self, name: str) -> str:
        return os.path.join(self.base_dir, f"{name}.json")

    def _read(self, name: str) -> Optional[Dict[str, Any]]:
        p = self._p(name)
        if not os.path.exists(p):
            return None
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None  # unreadable: the caller falls back (see current())

    def _write(self, name: str, doc: Dict[str, Any]) -> None:
        fd, tmp = tempfile.mkstemp(dir=self.base_dir, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(doc, f, ensure_ascii=False)
            os.replace(tmp, self._p(name))
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def store(self, catalog: List[Dict[str, Any]], source: Optional[str] = None,
              fresh_providers: Optional[List[str]] = None,
              scan_ts: Optional[float] = None) -> None:
        """New catalog -> 'current'; the old current steps down to
        'previous'. I write the previous first: if the current one failed, the
        previous one is still a valid snapshot anyway (never two half-written files).

        Per-provider CARRY-OVER (the piece that avoids false 'removed'): if
        `fresh_providers` is given — the set of providers that DID answer
        this round — for the providers that did NOT answer their
        models are carried over from the previous current. That way a provider that is down for a round does not
        vanish from the current one nor end up in 'removed'. Honest distinction: a
        provider that answers with ZERO models is among the fresh ones, so its
        models really disappear (a true removal); one that does NOT answer, no.
        If `fresh_providers` is None the catalog is taken as it is (no
        carry-over). The incoming catalog contains only fresh providers, so
        the two sets (new vs carried over) are disjoint: no duplicates.

        ⚠ §5 — WE PERSIST WHO WAS FRESH, AND SINCE WHEN. Before, `fresh_providers`
        came in, did the carry-over and was thrown away: the document written
        had a single `ts`, the one of NOW, even on the models carried over from
        earlier rounds. Three consequences, all silent:

          · **the carried-over data was re-dated as fresh.** A provider down for
            a week was carried over at every round and re-stamped "as of now"
            every time: the age was bounded by nothing and was not visible
            anywhere. `riportato ≠ fresco` (carried over ≠ fresh),
            like `assente ≠ vuoto` (absent ≠ empty).
          · **whoever reads could not know which slice they were looking at.** Coverage
            was deduced from the CONTENT ("there is at least one model of X, so X is
            covered"), which after a carry-over is true of old data.
          · and the worst: a **truly new** model on a provider that is down is
            not in the carried-over slice, so it turns up ABSENT from the catalog — and
            whoever analyzes has a rule that on this says *"the provider no longer
            lists it, it cannot be kept"*. **A mandatory replacement of a
            healthy model, decided on a snapshot from a week before.**

        So the document now carries:
          `fresh_providers`  who answered THIS round (absent = not
                             declared by the caller, which is not "nobody");
          `provider_seen`    who is present in the catalog, fresh or carried over;
          `provider_ts`      when the slice of EACH one was read — for the
                             carried-over ones it is the TRUE inherited date, not `now`.
        `provider_ts` is the one that counts: it is the only one that survives a chain
        of carry-overs without lying."""
        old = self._read("current")
        now = self._ora()
        # M2 (audit) — `scan_ts` is WHEN THE SLICE WAS READ, not when
        # it arrived here. In the manual pipeline (scan in the morning, send to K2
        # whenever it happens) the two are hours apart, and stamping the arrival makes
        # slices be born younger than they really are: it eats margin on the
        # threshold in exactly the wrong direction — they look fresh for longer than
        # they are. Absent: the arrival is used, which is what was done
        # before and is the best that is known.
        letta = float(scan_ts) if isinstance(scan_ts, (int, float)) else now
        # Never in the FUTURE: a skewed clock on the sender would make a slice
        # eternally young, which is the §5 defect with another cause.
        letta = min(letta, now)
        merged = list(catalog)
        fresh = set(fresh_providers or ())
        if fresh_providers is not None:
            # M1 (audit) — THE PRECONDITION IS DEFENDED, not documented.
            # "The incoming catalog contains only fresh providers" was just
            # written down: a caller that sent an ALREADY merged catalog
            # would re-date the carried-over data as fresh — the exact lie that this
            # block closes — and would duplicate the models. Today it does not happen; but
            # a guardian that holds only as long as the caller is kind is
            # not a guardian.
            intrusi = [m for m in catalog if m.get("provider") not in fresh]
            if intrusi:
                quali = sorted({str(m.get("provider", "")) for m in intrusi})
                logger.warning(
                    f"[RECRUIT_CATALOG] scartati {len(intrusi)} modelli di provider "
                    f"NON dichiarati fresh ({', '.join(quali)}): il catalogo in "
                    f"arrivo deve contenere solo provider freschi, o il carry-over "
                    f"li ridata.")
                merged = [m for m in catalog if m.get("provider") in fresh]
        # The per-slice date: the providers of THIS catalog carry the date
        # of the SCAN; the carried-over ones keep their own.
        provider_ts: Dict[str, float] = {
            str(m.get("provider", "")): letta for m in merged if m.get("provider")}
        if fresh_providers is not None and old is not None:
            carried = [m for m in old.get("catalog", []) if m.get("provider") not in fresh]
            merged = list(merged) + carried
            vecchi_ts = old.get("provider_ts") or {}
            for m in carried:
                p = str(m.get("provider", ""))
                if not p or p in provider_ts:
                    continue
                # Inherited if there is one; otherwise the date of the old document.
                # Never `now`: it would be the exact lie that this block closes.
                t = vecchi_ts.get(p, old.get("ts"))
                provider_ts[p] = float(t) if isinstance(t, (int, float)) else 0.0
        doc: Dict[str, Any] = {
            "catalog": merged, "ts": now, "source": source,
            "provider_seen": sorted({str(m.get("provider", ""))
                                     for m in merged if m.get("provider")}),
            "provider_ts": provider_ts,
        }
        # `None` does NOT become `[]`: "the caller does not declare it" and "nobody
        # answered" are two different things, and writing the second in place of the
        # first would make people believe in a total blackout that did not happen.
        if fresh_providers is not None:
            doc["fresh_providers"] = sorted({str(p) for p in fresh_providers})
        if old is not None:
            self._write("previous", old)
        self._write("current", doc)

    def current(self) -> Optional[Dict[str, Any]]:
        """Current doc {catalog, ts, source}. If unreadable or missing,
        falls back to the previous one — the circle always reads something valid.
        None only if there is really nothing."""
        return self._read("current") or self._read("previous")

    def previous(self) -> Optional[Dict[str, Any]]:
        return self._read("previous")

    def diff(self) -> Dict[str, Any]:
        """What changed: previous -> current. comparable=False if there is
        not yet a previous one to compare against (first catalog)."""
        cur = self._read("current")
        prev = self._read("previous")
        if cur is None or prev is None:
            return {"new": [], "removed": [], "price_changed": [],
                    "newly_deprecated": [], "comparable": False}
        d = catalog_diff(prev.get("catalog", []), cur.get("catalog", []))
        d["comparable"] = True
        return d
