"""A Main Circle from start to finish, with no keys and no network.

The engine is the real one (circle.py): the Oracle opens, the Elder brings what it knows, the Kid attacks, the
Oracle closes. The memory is the real one too (elder_memory.py), kept in RAM.
Only the models are stand-ins: a small class that answers each role with a scripted line and records what each role
was shown, and a function that turns a text into a vector by counting its words. Nothing here calls a provider. The
first four parts write nothing to disk; the fifth works in a temporary folder and removes it at the end.

    python examples/demo.py

What it shows, in order:
  1. one Main Circle, four turns;
  2. the same question with two spins: the whole debate runs twice, each time opened and closed by the Oracle, and
     the calls double;
  3. the memory: two patterns are stored, and the Elder's turn is given the one that is about the question;
  4. the command manifest: when a circle is asked for one, the Oracle's closing turn is shown the commands it may
     order;
  5. the bridge: a circle of the catalogue (`outpost_report`) reads a report left by a linked program, Outpost, and
     closes with three orders for it. Two are written in Outpost's mailbox and Outpost records them; the third is
     outside the circle's whitelist, so it is refused and archived, and the two around it still leave.
"""
import asyncio
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
logging.disable(logging.CRITICAL)

import circle  # noqa: E402
import circle_links  # noqa: E402
import circle_monk  # noqa: E402
import circle_pro  # noqa: E402
import circle_tower  # noqa: E402
import elder_memory  # noqa: E402
import prince  # noqa: E402

SCRIPT = {
    "oracle_open": "Opening position: sell to end users first. Elder, what do we know? Kid, attack it.",
    "elder": "What we know: agencies are cheaper to support, and end users teach more about the product.",
    "kid": "The position ignores a third option: agencies first, because one agency brings many end users.",
    "oracle_close": "Verdict: start with three agencies for one quarter, then decide on end users with their numbers.",
}

REMEMBERED = "When the product was sold to agencies first, one agency brought many end users within a quarter."
UNRELATED = "Database migrations run in a maintenance window, with a tested rollback script next to them."

REPORT = "Disk usage on the outpost reached 91%. Two jobs were retried."
ORDERS = [{"command": "note", "args": ["disk at 91%, two jobs retried"]},
          {"command": "flag", "args": ["maintenance", "on"]},          # not in the whitelist of `outpost_report`
          {"command": "task", "args": ["free space on the outpost"]}]


class _Role:
    def __init__(self, name):
        self.system_prompt = f"[stand-in system prompt for {name}]"


class StandInModel:
    """Answers like a model router would, without a model: one scripted line per role."""

    def __init__(self, closing=None):
        self.roles = {r: _Role(r) for r in ("kid", "elder", "oracle_open", "oracle_close", "oracle_training", "consul")}
        self.k2_grade_active = "standard"
        self.script = dict(SCRIPT, **({"oracle_close": closing} if closing else {}))
        self.calls = []

    async def acomplete(self, role, messages, max_tokens=None, grade_override=None):
        self.calls.append((role, messages))
        return {"content": self.script.get(role, f"(stand-in answer of {role})"), "model_used": "stand-in",
                "cost_usd": 0.0, "usage": None}

    def shown_to(self, role, part="user"):
        return [m["content"] for r, msgs in self.calls if r == role for m in msgs if m["role"] == part]


def stand_in_embedding(text, task_type="RETRIEVAL_DOCUMENT"):
    """A vector made by counting the words of the text: texts that share words fall near each other. Not a model."""
    vector = [0.0] * elder_memory.EMBEDDING_DIM
    for word in re.findall(r"[a-z]+", text.lower()):
        vector[zlib.crc32(word.encode()) % len(vector)] += 1.0
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return elder_memory._mark([x / norm for x in vector], "stand-in:word-count")


async def main():
    question = "Should the product be sold to end users or to agencies?"

    print("1. One Main Circle, four turns\n")
    model = StandInModel()
    session = await circle.Circle(model, box_name="default").run_main_circle(question)
    for turn in session.turns:
        print(f"   {turn.turn_number}. {turn.figure:<7} {turn.output}")
    print(f"\n   calls to the model: {len(model.calls)}")

    print("\n2. The same question, two spins\n")
    model = StandInModel()
    await circle.Circle(model, box_name="default").run_main_circle(question, spins=2)
    print(f"   calls to the model: {len(model.calls)}  ({', '.join(r for r, _ in model.calls)})")

    print("\n3. The memory: what the Elder is given before its turn\n")
    elder_memory._embed_sync = stand_in_embedding          # the only stand-in: the store and the search are real
    memory = elder_memory.WisdomMemory(":memory:")
    await memory.add_pattern("agencies-first", REMEMBERED, elder_memory.Domain.CROSS_DOMAIN, certified=True)
    await memory.add_pattern("migrations", UNRELATED, elder_memory.Domain.CROSS_DOMAIN, certified=True)
    model = StandInModel()
    await circle.Circle(model, elder_memory=memory, box_name="default").run_main_circle(question)
    given = "\n".join(model.shown_to("elder", part="system"))
    recalled, left_out = REMEMBERED in given, UNRELATED not in given
    stamps = sorted({row["embed_model"] for row in memory.conn.execute("SELECT embed_model FROM wisdom_patterns")})
    print(f"   stored: 2 patterns, each stamped with the model that made its vector: {stamps}")
    print(f"   the Elder's turn was given the pattern about the question: {recalled}")
    print(f"   and was not given the unrelated one: {left_out}")
    memory.close()

    print("\n4. The command manifest, shown to the Oracle's closing turn\n")
    block = circle._build_manifest_block("k2")
    model = StandInModel()
    await circle.Circle(model, box_targets="k2", box_name="default").run_main_circle(question, manifest_ref="k2")
    seen = any(block.strip()[:200] in text for text in model.shown_to("oracle_close"))
    for line in block.strip().splitlines()[:8]:
        print(f"   {line}")
    print("   ...")
    print(f"\n   the Oracle's closing turn was shown this block: {seen}")
    asked_without = StandInModel()
    await circle.Circle(asked_without, box_name="default").run_main_circle(question)
    hidden = not any(block.strip()[:200] in text for text in asked_without.shown_to("oracle_close"))
    print(f"   and a circle that did not ask for a manifest was not: {hidden}")
    stamped = stamps == ["stand-in:word-count"]

    print("\n5. The bridge: a circle sends three orders to a linked program, and one is refused\n")
    work = tempfile.mkdtemp(prefix="circle_kingdom_demo_")
    try:
        bridged = await bridge(work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if not (seen and hidden and recalled and left_out and stamped and len(session.turns) == 4 and bridged):
        sys.exit("the demo did not behave as described")


async def bridge(work):
    """Part 5. Everything is the real thing but the model: the catalogue entry, the Monk that holds the box, the
    Prince that delivers, the Tower that archives a refusal, and Outpost, run as the separate program it is."""
    # Three things are switched on by hand, and nothing is delivered until all three are: the link is declared,
    # its mailbox is its slot under the links' root, and a box is allowed to command it.
    root = os.path.join(work, "links_mail")
    os.environ.update(CIRCLE_LINKS="outpost:outpost_commands", CIRCLE_LINKS_MAIL_ROOT=root,
                      OUTPOST_MAIL_DIR=os.path.join(root, "outpost"))
    circle_links.reset()
    monk = circle_monk.CircleMonk(db_path=os.path.join(work, "monk.db"))
    await monk.register_reunion("outpost", box_targets="outpost")
    tower = circle_tower.CircleTower(os.path.join(work, "tower"))

    verdict = "\n".join(["Verdict: the disk is the problem, act on it.", prince.COMMANDS_MARKER_START,
                         json.dumps(ORDERS), prince.COMMANDS_MARKER_END])
    model = StandInModel(closing=verdict)
    spec = circle_pro.spec("outpost_report")
    session = await circle_pro.run_pro(circle.Circle(model, box_targets="outpost", box_name=spec.box), spec,
                                       {"outpost_report": REPORT})
    delivered = await prince.Prince(monk=monk, tower=tower).relay_outbound(session)
    print(f"   the circle ran {len(model.calls)} turns ({', '.join(r for r, _ in model.calls)}) and closed with "
          f"{len(ORDERS)} orders")
    print(f"   orders written in Outpost's mailbox by the Prince: {delivered}")

    # Outpost is another program: it shares a folder and a file format with Circle Kingdom, not code.
    ran = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "outpost.py"), "once"],
                         env=dict(os.environ), capture_output=True, text=True)
    print(f"   $ python outpost.py once\n   {ran.stdout.strip()}")
    ledger = os.path.join(root, "outpost", prince.INBOX, "received.jsonl")
    recorded = [json.loads(line) for line in open(ledger, encoding="utf-8")] if os.path.exists(ledger) else []
    recorded.sort(key=lambda line: str(line.get("type")))      # two orders of one verdict have no order of their own
    for line in recorded:
        order = line.get("order") or {}
        print(f"   Outpost's ledger: {line.get('type')}: {order.get('text') or order.get('title')!r}, issued by "
              f"{line.get('source')!r}")
    refused = tower.read_failures(prince.TOWER_CATEGORY)
    for entry in refused:
        print(f"   archived in the Tower, not delivered: {entry.get('reason')}")
    monk.close()
    texts = [(x.get("type"), (x.get("order") or {}).get("text") or (x.get("order") or {}).get("title"))
             for x in recorded]
    return (delivered == 2 and ran.returncode == 0
            and texts == [("note", ORDERS[0]["args"][0]), ("task", ORDERS[2]["args"][0])]
            and [e.get("reason") for e in refused] == ["command_not_allowed_for_circle"])


if __name__ == "__main__":
    asyncio.run(main())
