"""
outpost_commands.py — the command set of Outpost, a small program linked to Circle Kingdom (dafare 273).

Outpost is not a kingdom. It is the test program on the other side of K2's bridge: a circle may be
shown these commands and may send them as orders, and Outpost leaves data for a circle to read.
K2 knows it only when CIRCLE_LINKS names it (see circle_links.py):

    CIRCLE_LINKS=outpost:outpost_commands
    OUTPOST_MAIL_DIR=<CIRCLE_LINKS_MAIL_ROOT>/outpost

This module is deliberately NOT in kingdom_manifest.COMMAND_SETS: that table is read by the Palace,
and a link is not a Palace target.

WHERE THE MAILBOX IS. K2 decides it, not this module: the orders for a link are written in the link's
slot, <CIRCLE_LINKS_MAIL_ROOT>/<link name>/ (circle_links.py, rule 3). OUTPOST_MAIL_DIR is the folder
Outpost READS, and K2 only compares it with the slot: not set, or set to any other folder, and the
link is not active — an order for Outpost is archived in K2's Tower instead of being written anywhere.
There is no default: a link is switched on by writing where it reads.
"""
from kingdom_manifest import Command, CommandError, Kingdom, Risk

FLAG_STATES = ("on", "off")


def _build_note(args, trust_paths: bool = False):
    if not args:
        return None
    return {"type": "note", "text": " ".join(str(a) for a in args)}


def _build_task(args, trust_paths: bool = False):
    if not args:
        return None
    return {"type": "task", "title": " ".join(str(a) for a in args)}


def _build_flag(args, trust_paths: bool = False):
    if not args:
        return None
    if len(args) != 2 or str(args[1]).lower() not in FLAG_STATES:
        raise CommandError(f"flag takes a name and one of {FLAG_STATES} (received: {list(args)!r}).")
    return {"type": "flag", "name": str(args[0]), "state": str(args[1]).lower()}


COMMANDS = [
    Command(
        name="note", verb="note",
        build=_build_note, risk=Risk.SAFE,
        usage="note <text>",
        princess_desc="Leave a note in Outpost's ledger",
        reply="Note sent to Outpost.",
    ),
    Command(
        name="task", verb="task",
        build=_build_task, risk=Risk.SAFE,
        usage="task <title>",
        princess_desc="Open a task in Outpost's ledger",
        reply="Task sent to Outpost.",
    ),
    Command(
        name="flag", verb="flag",
        build=_build_flag, risk=Risk.SAFE,
        usage="flag <name> on|off",
        princess_desc="Switch one of Outpost's flags on or off",
        reply="Flag sent to Outpost.",
    ),
]

KINGDOM = Kingdom(
    key="outpost",
    label="Outpost — a linked test program",
    commands=COMMANDS,
    mail_dir_env="OUTPOST_MAIL_DIR",
    mail_dir_default="",
    default=False,
)
