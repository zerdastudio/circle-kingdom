"""
circle_links.py — the programs Circle Kingdom is linked to (dafare 273).

A LINK is a program outside the kingdoms that a circle may send orders to and that may leave data for
a circle: it has a command set (a module exposing KINGDOM, like k2_commands.py) and a mailbox. Links
are declared in ONE variable of K2:

    CIRCLE_LINKS=outpost:outpost_commands            (name:module, comma separated; empty = no links)

Three rules, and they are why this file exists:

  1. A link is never a kingdom. The keys of kingdom_manifest.COMMAND_SETS ("k1", "k2") are RESERVED:
     an entry that uses one is refused. The Prince resolves its targets HERE and nowhere else, so it
     cannot resolve a kingdom's mailbox by construction — not only because a gate says no.
  2. Links live in a registry of their own (a LazyRegistry built from the validated text), never in
     kingdom_manifest.SHARED. The Palace reads SHARED: a link is not a Palace target, not even when
     both run in one interpreter.
  3. K2 writes the orders for a link in ONE place, the link's SLOT: <CIRCLE_LINKS_MAIL_ROOT>/<name>/.
     The root is a row of K2's own table of paths (circle_paths.py); the slot is derived from the
     link's NAME and is never taken from configuration. The mailbox the link declares for itself
     (the variable its command set names: OUTPOST_MAIL_DIR) is only COMPARED with the slot: not set,
     or set to any other place, and the link is NOT ACTIVE.
     It is a positive rule on purpose. Until 20/12 this rule was a list of forbidden places ("not
     the mailbox of a kingdom, of K2, of another link"), and such a list cannot be closed from
     here: in its own container K2 does not even know where K1's mailbox is, so a link pointed at
     it was active (review of step 3a, D1). "Only inside the root" needs to know nothing about K1.
     NOTHING IS REMEMBERED: whether a link is active is computed again at every call. A command set
     that arrives after the start, or changes with a reload, is compared like any other (D3, D4).
     And at every WRITE the Prince asks again, with write_root(): the root it writes under is the
     very value the rule was just applied to — not a second reading of it — and from there it
     walks the slot refusing a symlink (D2; second review, C1).
     The root must be a place of its own: not a mailbox, and not any other folder or file of K2's
     table of paths. To know that, the mailboxes of the kingdoms are RESOLVED here (as far as this
     process can), at every check: it is the links' registry that reads them, to keep away from
     them. Nothing is ever written there, and the Prince still asks this module only for links.

The module named in CIRCLE_LINKS is imported: it is operator configuration, trusted like every other
line of the env. An envelope carries data only and can never name a module.

With no links declared nothing here builds anything, and K2 behaves as it did before the bridge
came back.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Dict, List, Optional, Tuple

from kingdom_manifest import COMMAND_SETS, LazyRegistry, SHARED, resolve_mail_dir

logger = logging.getLogger("Kingdom2.Links")

ENV_VAR = "CIRCLE_LINKS"
ROOT_VAR = "CIRCLE_LINKS_MAIL_ROOT"          # a row of circle_paths.CIRCLE_PATHS
DISTINCT_USERS_VAR = "CIRCLE_LINKS_DISTINCT_USERS"
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_MODULE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def parse_links(raw: Optional[str]) -> Tuple[Dict[str, str], List[str]]:
    """'name:module,name:module' -> ({name: module}, [why each refused entry was refused]).

    One bad entry is refused alone; the others stay. Never raises."""
    table: Dict[str, str] = {}
    refused: List[str] = []
    for entry in (raw or "").split(","):
        entry = entry.strip()
        if not entry:
            continue
        name, sep, module = entry.partition(":")
        name, module = name.strip(), module.strip()
        if not sep or not _NAME.match(name) or not _MODULE.match(module):
            refused.append(f"{entry!r}: expected name:module, name in lowercase letters, digits, underscore")
        elif name in COMMAND_SETS:
            refused.append(f"{entry!r}: {name!r} is the name of a kingdom, and a kingdom is never a link")
        elif name in table:
            refused.append(f"{entry!r}: {name!r} is declared twice, the first one stays")
        else:
            table[name] = module
    return table, refused


class _Links:
    """The links of this process: the validated table, its registry, and which ones are active."""

    def __init__(self, raw: Optional[str]):
        self.table, self.refused = parse_links(raw)
        for why in self.refused:
            logger.error(f"[LINKS] {ENV_VAR} entry refused — {why}")
        self.registry = LazyRegistry(command_sets=dict(self.table))


_links: Optional[_Links] = None


def _current() -> _Links:
    global _links
    if _links is None:
        _links = _Links(os.environ.get(ENV_VAR, ""))
    return _links


def reset() -> None:
    """Forget what was read: the next call reads CIRCLE_LINKS again. Used by the benches. In
    production CIRCLE_LINKS is read once per process: declaring a link takes a restart. (Whether a
    declared link is ACTIVE is another matter: that is never remembered, see rule 3.)"""
    global _links
    _links = None


def declared() -> List[str]:
    """The link names declared in CIRCLE_LINKS and accepted, active or not."""
    return list(_current().table)


def active() -> List[str]:
    """The links the Prince may deliver to: declared, and whose own mailbox is their slot under
    the root. Computed now, every time."""
    cur = _current()
    return [n for n in cur.table if not _why_off(cur, n)]


def is_active(name: str) -> bool:
    cur = _current()
    return bool(name) and name in cur.table and not _why_off(cur, name)


def why_off(name: str) -> str:
    """Why a declared link is not active, or '' (active, or not declared at all)."""
    cur = _current()
    return _why_off(cur, name) if name in cur.table else ""


def distinct_users() -> bool:
    """True when K2 and the linked programs run as DIFFERENT users (DISTINCT_USERS_VAR=1). Then an
    envelope whose file belongs to K2's own user is refused: no linked program could have written
    it. With one user for everything the check would refuse every envelope, and it would protect
    nothing: a program that runs as K2's user can already read what K2 reads. Off by default."""
    return os.environ.get(DISTINCT_USERS_VAR, "").strip() == "1"


def write_root(name: str) -> Tuple[str, str]:
    """(the real root to write the orders of `name` under, why NOT) — for the moment of the write.

    The root is read ONCE and the whole rule is applied to that value: the root is a place of its
    own, and the link's mailbox is its slot under it. The Prince writes under the value returned
    here. Until the second review of step 3a the Prince read the root a second time for the write,
    and the rule had been applied to the first reading only: a root re-pointed between the gate and
    the write was not looked at (C1)."""
    cur = _current()
    root = mail_root()
    if name not in cur.table:
        return root, "not a link declared in CIRCLE_LINKS"
    return root, _why_off(cur, name, root)


def get(name: str):
    """The command set (Kingdom object) of a declared link, or None. Never raises."""
    cur = _current()
    return cur.registry.get(name) if name in cur.table else None


def mail_root() -> str:
    """The real path of the root of the links' mailboxes, or '' when it does not resolve."""
    try:
        from circle_paths import circle_path
        return _norm(circle_path(ROOT_VAR))
    except Exception as e:                                  # the table of paths must never stop the links
        logger.warning(f"[LINKS] {ROOT_VAR} is not readable: {e}")
        return ""


def mail_dir(name: str) -> Optional[str]:
    """The SLOT of a declared link, <root>/<name>: the only folder K2 writes its orders in. None for
    a name that is not a declared link (a kingdom never is) or when the root does not resolve.
    Derived from the name: nothing a link configures can move it."""
    root = mail_root()
    return os.path.join(root, name) if root and name in _current().table else None


def manifest_for(ref: str):
    """The command set a circle may be SHOWN for `ref`: a kingdom's (from SHARED, as always) or a
    link's. The two sets of names cannot overlap: kingdom names are reserved in parse_links."""
    if ref in SHARED.declared_keys():
        return SHARED.get(ref)
    return get(ref)


def known_targets() -> List[str]:
    """Every key a box may list in box_targets: the kingdoms and the declared links."""
    return list(SHARED.declared_keys()) + [n for n in declared() if n not in SHARED.declared_keys()]


def reload_all() -> List[str]:
    """Re-read from disk the command sets of the links already imported (the reload order)."""
    return _current().registry.reload_all()


def _norm(path: Optional[str]) -> str:
    return os.path.realpath(os.path.abspath(path)) if path else ""


def _overlap(a: str, b: str) -> bool:
    """True when one of the two folders is the other, or is inside it."""
    a, b = a.rstrip(os.sep), b.rstrip(os.sep)
    return a == b or a.startswith(b + os.sep) or b.startswith(a + os.sep)


def _root_problem(root: str) -> str:
    """Why the root cannot hold the links' mailboxes, or ''. The root must be a place of its own:
    it must not be, contain or be inside any other path of K2's table (its own mailbox, its Tower,
    its databases...), nor the mailbox of a kingdom as far as this process can resolve it. (K1's
    real mailbox may be unknown here: that is why the rule is the root, and the comparison with
    the kingdoms is one more belt, not the rule.)"""
    if not root:
        return f"{ROOT_VAR} does not resolve to a folder"
    others: List[Tuple[str, str]] = []
    try:
        from circle_paths import CIRCLE_PATHS, circle_path
        for var in CIRCLE_PATHS:
            if var != ROOT_VAR:
                who = "K2 itself" if var == "CIRCLE_MAIL_DIR" else f"K2's own path {var}"
                others.append((who, _norm(circle_path(var))))
    except Exception as e:
        # Fail-closed: a comparison made on half the list is not a comparison.
        return f"K2's own paths are not readable, the links' root cannot be compared with them ({e})"
    for kd in SHARED.all():
        others.append((f"kingdom '{kd.key}'", _norm(resolve_mail_dir(kd))))
    for who, path in others:
        if path and _overlap(root, path):
            what = "the mailbox of " if who.startswith(("K2 itself", "kingdom")) else ""
            return f"the links' root ({root}) and {what}{who} ({path}) are one inside the other"
    return ""


def _why_off(cur: _Links, name: str, root: Optional[str] = None) -> str:
    """Why the declared link `name` is not active NOW, or ''. Never cached (rule 3). `root` is given
    by write_root(), so that the rule is applied to the very value the write will use."""
    if root is None:
        root = mail_root()
    problem = _root_problem(root)
    if problem:
        return problem
    kd = cur.registry.get(name)
    if kd is None:
        return (f"its command set (module '{cur.table[name]}') does not load, or the KINGDOM in it "
                f"is not named '{name}'")
    own = resolve_mail_dir(kd)
    if not own:
        return (f"its mailbox is not configured ({getattr(kd, 'mail_dir_env', '') or 'no variable'} "
                f"is not set): it must be its slot, {os.path.join(root, name)}")
    slot = os.path.join(root, name)
    if _norm(own) != slot:
        return f"its mailbox ({_norm(own)}) is not its slot under {ROOT_VAR} ({slot})"
    return ""
