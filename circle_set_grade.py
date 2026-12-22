#!/usr/bin/env python3
"""
circle_set_grade.py — terminal command to switch K2's Circle grade
(premium/standard) on an ALREADY RUNNING circle_dragon.py, no restart.

Kid + Elder + Oracle move together as one unit — there's no per-role grade.
Consul, Ranger, and Prince are untouched by this switch.

How it works: this just writes one JSON file into the Royal Mail inbox
(kingdom2_mail/king_to_kingdom/ by default — same folder/convention as every
other King order). circle_dragon.py's main loop already polls that folder
every tick; it queues the change and applies it the moment no circle is
currently in flight (never mid-session — see circle_dragon.py's "GRADE
SWITCH" block and circle_smuggler_setup.py's apply_grade()). If the daemon
is busy, the switch may take a little longer — it will not apply it early
just to be fast.

Usage:
    python circle_set_grade.py premium
    python circle_set_grade.py standard

Automating later: this is a plain script with a normal exit code (0 on
success, 1 on bad input) — call it from cron, another script, CI, whatever.
Nothing here depends on an interactive terminal.
"""
from __future__ import annotations
import sys
import os
import json
import time
import uuid

from circle_paths import circle_path
MAIL_DIR = circle_path("CIRCLE_MAIL_DIR")
INBOX    = os.path.join(MAIL_DIR, "king_to_kingdom")


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1].strip().lower() not in ("premium", "standard"):
        print("Uso: python circle_set_grade.py premium|standard", file=sys.stderr)
        return 1

    grade = sys.argv[1].strip().lower()
    os.makedirs(INBOX, exist_ok=True)

    order = {"type": "set_grade", "grade": grade}
    ts     = time.strftime("%Y%m%d-%H%M%S")
    suffix = uuid.uuid4().hex[:8]
    path   = os.path.join(INBOX, f"{ts}-{suffix}-set_grade.json")
    tmp    = path + ".tmp"

    # Atomic write (tmp + os.replace), same pattern already used in
    # circle_royal_mail.py — avoids a half-written file being read mid-write
    # if the daemon's poll happens to land in the same instant.
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(order, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)

    print(f"Ordine scritto: {path}")
    print(f"  {{\"type\": \"set_grade\", \"grade\": \"{grade}\"}}")
    print("Il Regno lo applicherà al prossimo giro libero (nessun circle in corso).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
