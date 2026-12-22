#!/usr/bin/env python3
"""
lawyer.py — who may issue which commands.

ONE rule, read by TWO gates at two different moments:

  1. when the manifest is SHOWN     (circle._build_manifest_block)
  2. when a command is DELIVERED    (prince._dispatch_one_command)

Two and not one because they are separated in time: between the turn that
proposes and the moment the commands leave, the session can be resumed from a
transcript. It is the same shape box_may_target already has for TARGETS: here
we go one level down, from the kingdom to the single commands.

Why they must read the SAME function and not two copies: if the rule were
written twice there would be a combination in which the Oracle sees commands
it will never be able to deliver — or worse the opposite, hidden commands that
leave anyway. The second case is the more insidious one, because it looks like
a protection and is not: hiding a command from the manifest does not stop an
Oracle from issuing it, since it can know the name from elsewhere (its own
operations manual, which documents it precisely in order to forbid it).

WHITELIST, not blacklist. `None` = all commands, that is, the behavior it
always had. A tuple = only those. The choice is fail-closed: a NEW command
added to the registry stays invisible to the circles that declare a list,
until someone authorizes it. With a blacklist it would be the opposite — a
new and dangerous command visible by default to every circle, and nobody
would notice.
"""
from __future__ import annotations

import logging
from typing import Iterable, Optional

logger = logging.getLogger("Kingdom2.Lawyer")

# The value that means "no restriction". Explicit because `None` and
# `()` must stay DISTINCT: None = all, () = none. An empty tuple that
# degraded to "all" would be the worst failure of this file.
# NB (07/08, audit R4-4): a SPEC can no longer declare `commands=()` —
# circle_pro refuses it at construction. Here the distinction stays identical,
# as a belt: this module receives iterables from anyone, not only from the
# catalog, and the degradation would still be the worst failure.
TUTTI = None


def permesso(nome: str, consentiti: Optional[Iterable[str]] = TUTTI) -> bool:
    """May this circle use `nome`?

    consentiti=None  -> yes, any command (the behavior it always had)
    consentiti=(...) -> only the listed ones
    consentiti=()    -> none: the circle reasons but does not dispatch
    """
    if consentiti is TUTTI:
        return True
    return nome in set(consentiti)


def filtra(comandi: Iterable, consentiti: Optional[Iterable[str]] = TUTTI) -> list:
    """The only commands this circle may see, in registry order.

    Takes objects with `.name` (Command from kingdom_manifest) and returns the
    filtered list. The registry order is kept: the whitelist says WHO, not in
    what order.
    """
    if consentiti is TUTTI:
        return list(comandi)
    ok = set(consentiti)
    return [c for c in comandi if getattr(c, "name", None) in ok]


def verifica(consentiti: Optional[Iterable[str]], nomi_reali: Iterable[str],
             dove: str = "") -> list:
    """The declared names that do NOT exist in the registry. Empty list = all good.

    A misspelled name ('jobb' for 'job') is not a loud error: it is one command
    fewer, silently, and the circle loses a power without anyone saying so.
    This makes it visible. It does not raise — the caller decides whether it is
    a refusal at import or a log line, because the registry is not always
    loadable at the moment the spec is built.
    """
    if consentiti is TUTTI:
        return []
    reali = set(nomi_reali)
    fantasmi = sorted(n for n in set(consentiti) if n not in reali)
    if fantasmi and dove:
        logger.warning(
            f"[LAWYER] {dove}: {fantasmi} non esistono nel registro comandi — "
            f"quel potere non arrivera' mai al cerchio. Refuso, o comando "
            f"rinominato/rimosso dal regno.")
    return fantasmi
