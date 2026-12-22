#!/usr/bin/env python3
"""
outpost.py — Outpost, a small program linked to Circle Kingdom (dafare 273).

It stands on the other side of K2's bridge and does one thing in each direction: it RECEIVES the
orders a circle sends it, and it LEAVES a report for a circle to read.

    python outpost.py once                  read the orders waiting in the mailbox, record them, archive them
    python outpost.py run                   the same, forever, every OUTPOST_POLL_SEC seconds (default 2)
    python outpost.py status                how many orders were received, how many are waiting
    python outpost.py send report <file>    leave the text of <file> for K2, as an envelope of kind `report`

Standard library only, and no import from Circle Kingdom: the two programs share a folder and a
file format, not code.

The mailbox is OUTPOST_MAIL_DIR, Outpost's slot under K2's root of the links. Outpost does not write
in the slot itself (it is K2's): it writes in the two folders inside it.
    king_to_kingdom/                 one JSON file per order, written by K2's Prince
    king_to_kingdom/_processed/      the orders already recorded
    king_to_kingdom/received.jsonl   the ledger: one line per order received
    to_k2/                           one JSON file per envelope, published here; K2 takes them away

An envelope is {"kind": <name>, "payload": {...}}: data only. It is K2 that decides which circle a
kind opens, and when; Outpost never sends by itself, `send` is run by hand.

WHAT IT GUARANTEES. Recording and archiving are two writes. The identity of a delivery is the NAME of
the order file: the ledger line carries it, and an order whose file name is already in the ledger is
archived without a second line. So a stop between the two writes makes the same order be read again,
and counted once.
"""
import json
import os
import re
import sys
import time

INBOX = "king_to_kingdom"
ARCHIVE = "_processed"
LEDGER = "received.jsonl"
OUTBOX = "to_k2"
# The two sides of the bridge share a file format, not code: these two say what K2's reader accepts,
# so that what cannot be read is refused HERE, where the person who sends it can see why.
MAX_ENVELOPE_BYTES = 1 << 20
KIND = r"^[a-z][a-z0-9_]{0,63}\Z"       # \Z, not `$`: "report\n" is not a kind


def _mail_dir():
    path = os.environ.get("OUTPOST_MAIL_DIR", "").strip()
    if not path:
        sys.exit("OUTPOST_MAIL_DIR is not set: Outpost has no mailbox to read.")
    return path


def _ledger(mail_dir):
    """Where the ledger is: inside the inbox, the folder Outpost owns. (Until 20/12 it was in the slot
    itself, which belongs to K2 and which a linked program must not be able to write: with the right
    permissions the first order would have stopped on it.)"""
    return os.path.join(mail_dir, INBOX, LEDGER)


def _recorded(mail_dir):
    """The order file names already in the ledger. A ledger left in the slot by an older Outpost is
    still READ, so that what it recorded is not recorded twice; nothing is written there any more."""
    names = set()
    for path in (os.path.join(mail_dir, LEDGER), _ledger(mail_dir)):
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    try:
                        names.add(json.loads(line)["file"])
                    except Exception:
                        continue                # a torn last line is not an order received
    return names


def once(mail_dir):
    """Record and archive every order waiting. Returns (recorded now, already recorded, unreadable)."""
    inbox = os.path.join(mail_dir, INBOX)
    archive = os.path.join(inbox, ARCHIVE)
    ledger_path = _ledger(mail_dir)
    os.makedirs(archive, exist_ok=True)
    seen = _recorded(mail_dir)
    new = again = bad = 0
    for name in sorted(n for n in os.listdir(inbox) if n.endswith(".json")):
        src = os.path.join(inbox, name)
        try:
            with open(src, encoding="utf-8") as f:
                order = json.load(f)
            if not isinstance(order, dict):
                raise ValueError("an order is a JSON object")
        except Exception as e:
            os.replace(src, os.path.join(archive, name + ".bad"))
            print(f"[outpost] unreadable order {name}: {e}")
            bad += 1
            continue
        if name in seen:
            again += 1
        else:
            line = {"file": name, "received_at": time.time(), "type": order.get("type"),
                    "source": order.get("source"), "origin": order.get("origin"),
                    "session_id": order.get("session_id"), "order": order}
            with open(ledger_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            seen.add(name)
            new += 1
        os.replace(src, os.path.join(archive, name))
    return new, again, bad


def status(mail_dir):
    """received: orders recorded; waiting: orders in the inbox not recorded yet; left: envelopes
    published for K2 that K2 has not taken yet."""
    inbox, outbox = os.path.join(mail_dir, INBOX), os.path.join(mail_dir, OUTBOX)
    waiting = len([n for n in os.listdir(inbox) if n.endswith(".json")]) if os.path.isdir(inbox) else 0
    left = len([n for n in os.listdir(outbox) if n.endswith(".json")]) if os.path.isdir(outbox) else 0
    return {"received": len(_recorded(mail_dir)), "waiting": waiting, "left": left}


def send(mail_dir, kind, path):
    """Leave one envelope for K2, written whole (a file apart, then renamed). Returns its name."""
    if not re.fullmatch(KIND, kind or ""):
        raise ValueError(f"a kind is a lowercase letter, then lowercase letters, digits and underscores, "
                         f"64 characters at most (received: {kind!r})")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if not text.strip():
        raise ValueError("the file is empty: there is no report to leave")
    body = json.dumps({"kind": kind, "payload": {"report": text}}, ensure_ascii=False).encode("utf-8")
    if len(body) > MAX_ENVELOPE_BYTES:
        raise ValueError(f"the envelope would be {len(body)} bytes: K2 reads {MAX_ENVELOPE_BYTES} at most")
    box = os.path.join(mail_dir, OUTBOX)
    os.makedirs(box, exist_ok=True)
    # The name says WHEN, to the nanosecond and IN UTC, so that names sort in the order they were published
    # (K2 takes them in that order), and nothing of the kind. Not local time: the night the clocks go back
    # the same hour comes twice, and an envelope of 02:00 after the change would sort before one of 02:59
    # before it.
    now = time.time_ns()
    name = (f"{time.strftime('%Y%m%d-%H%M%S', time.gmtime(now // 10**9))}-{now % 10**9:09d}-"
            f"{os.urandom(3).hex()}.json")
    tmp = os.path.join(box, name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(body)
    os.replace(tmp, os.path.join(box, name))
    return name


def main(argv):
    command = argv[1] if len(argv) > 1 else ""
    if command == "once":
        new, again, bad = once(_mail_dir())
        print(f"[outpost] orders recorded: {new}; already recorded: {again}; unreadable: {bad}")
    elif command == "run":
        mail_dir, pause = _mail_dir(), float(os.environ.get("OUTPOST_POLL_SEC", "2"))
        print(f"[outpost] reading {os.path.join(mail_dir, INBOX)} every {pause:g}s — Ctrl-C to stop")
        try:
            while True:
                new, again, bad = once(mail_dir)
                if new or again or bad:
                    print(f"[outpost] orders recorded: {new}; already recorded: {again}; unreadable: {bad}")
                time.sleep(pause)
        except KeyboardInterrupt:
            pass
    elif command == "status":
        print(json.dumps(status(_mail_dir())))
    elif command == "send" and len(argv) == 4:
        try:
            name = send(_mail_dir(), argv[2], argv[3])
        except (OSError, ValueError) as e:
            print(f"[outpost] not sent: {e}")
            return 1
        print(f"[outpost] envelope left for K2: {name}")
    else:
        print(__doc__.strip())
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
