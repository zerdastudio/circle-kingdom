"""
circle_royal_mail.py — The King's mailbox for Kingdom 2 only (the PRIVATE
mail of the King with K2). File-on-disk, no dependencies.

Forked from K1's royal_mail.py for the same reason as circle_witch.py /
circle_scholar.py: kingdom isolation. This file is for King<->K2 traffic
ONLY — orders like "force_muse", status notifications, etc. It is NOT where
cross-kingdom (K1<->K2) data flows; that's circle_kingdom_exchange.py, a
deliberately separate, deliberately shared folder both kingdoms read/write.
Conflating the two (as the pre-fork code did, reading raw K1 report files
out of the same MAIL_DIR the King's orders lived in) is exactly what this
split undoes.

Two directions, two folders, both under a K2-scoped base_dir (default
kingdom2_mail — NOT "kingdom_mail", which is what K1 defaults to; sharing
that default was a silent collision waiting to happen):
  * OUTBOX  kingdom_to_king/   — the Kingdom drops notifications FOR the King here
                                 (e.g. "in stand-by, awaiting orders"). You read them.
  * INBOX   king_to_kingdom/   — YOU drop orders here for the Kingdom to pick up
                                 (a circle to convene, or a "force_muse" command).

The Kingdom never blocks waiting on the King. It notifies once when it goes quiet,
then keeps slow-polling the inbox; if the King never answers, the Kingdom still
inches forward. An injected order is seen on the next poll — no missed wake-ups.

Orders are plain JSON files. A minimal order looks like:
    {"type": "force_muse", "note": "run the Muse now"}
    {"type": "main_circle", "subject": "..."}           # convene a Main Circle
    {"type": "note", "text": "prioritise pricing"}      # context for the next council

18/08 — HERE THERE WAS AN EXAMPLE `{"type": "job", ...}`, and as of today it is false: the King
removed `batch` and `job` from K2 (DA_FARE item N). A `job` order
left in this folder no longer queues anything — it falls into the "unknown
type" branch of circle_dragon._handle_king_order and is declared in the log.
This docstring is the only place that says WHAT to write in here:
leaving a retired example in it taught people to write an order that never arrives.
"""
from __future__ import annotations

import os
import json
import time
import uuid
import logging
from typing import Any, Dict, List

logger = logging.getLogger("Kingdom2.RoyalMail")


class CircleRoyalMail:
    def __init__(self, base_dir: str = "kingdom2_mail"):
        self.outbox = os.path.join(base_dir, "kingdom_to_king")
        self.inbox = os.path.join(base_dir, "king_to_kingdom")
        self.archive = os.path.join(base_dir, "king_to_kingdom", "_processed")
        for d in (self.outbox, self.inbox, self.archive):
            os.makedirs(d, exist_ok=True)
        logger.info(f"[MAIL] Posta del Re pronta. Tu leggi: {self.outbox}/ ; tu scrivi ordini: {self.inbox}/")

    # ---- Kingdom -> King (notifications you read) ----
    def notify(self, kind: str, message: str, unique: bool = False, **extra: Any) -> str:
        """
        `unique`: for rolling STATUS notices (e.g. standby), keep only the latest — delete
        prior notices of the same kind first, so they never pile up in the King's outbox
        across runs. Normal notifications (work_incomplete, etc.) still append, one each.

        Filename includes a uuid4 suffix (not just second-resolution timestamp+kind):
        under concurrent sessions, two notify() calls with the same kind in the same
        second used to collide on the exact same path — confirmed the same failure
        mode as circle_pyramid.py's drop() had (see that file's fix for the concurrent
        stress-test that reproduced it: 49/50 writes lost). Write is now atomic
        (tmp + os.replace) too, matching Pyramid, instead of a direct open(path, "w").
        """
        if unique:
            try:
                for n in os.listdir(self.outbox):
                    if n.endswith(f"-{kind}.json"):
                        try:
                            os.remove(os.path.join(self.outbox, n))
                        except Exception:
                            pass
            except Exception:
                pass
        ts = time.strftime("%Y%m%d-%H%M%S")
        unique_suffix = uuid.uuid4().hex[:8]
        path = os.path.join(self.outbox, f"{ts}-{unique_suffix}-{kind}.json")
        doc = {"ts": time.time(), "kind": kind, "message": message, **extra}
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(doc, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
            logger.info(f"[MAIL] ✉️  Notifica al Re: {kind} — {message}")
        except Exception as e:
            logger.warning(f"[MAIL] notifica fallita: {e}")
        return path

    # ---- King -> Kingdom (orders you inject) ----
    def pending_orders(self) -> List[Dict[str, Any]]:
        """Read (and archive) any orders the King dropped in the inbox. Never raises."""
        orders: List[Dict[str, Any]] = []
        try:
            names = sorted(n for n in os.listdir(self.inbox)
                           if n.endswith(".json") and not n.startswith("_"))
        except Exception:
            return orders
        for name in names:
            src = os.path.join(self.inbox, name)
            try:
                with open(src, encoding="utf-8") as f:
                    order = json.load(f)
                order["_file"] = name
                orders.append(order)
                os.replace(src, os.path.join(self.archive, name))  # archive so it's processed once
            except Exception as e:
                # Unreadable/empty/malformed order: warn ONCE and move it aside so we don't
                # retry it on every loop (that was an infinite-warning trap). It lands in
                # _processed/ renamed .bad for you to inspect.
                logger.warning(f"[MAIL] ordine illeggibile '{name}' messo in quarantena: {e}")
                try:
                    os.replace(src, os.path.join(self.archive, name + ".bad"))
                except Exception:
                    pass
        if orders:
            logger.info(f"[MAIL] 📥 {len(orders)} ordine/i dal Re raccolti.")
        return orders

    def has_pending(self) -> bool:
        try:
            return any(n.endswith(".json") and not n.startswith("_") for n in os.listdir(self.inbox))
        except Exception:
            return False
