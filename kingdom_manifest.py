"""
kingdom_manifest.py — shared command-manifest schema.

WHY THIS FILE EXISTS
---------------------
Before this: king.py, circle_king.py, pet.py and prompt_princess.md each had
their OWN hand-written idea of what commands exist. Adding a command meant
editing up to four files by hand, and they silently drifted (K1's `journal`
command existed in the CLI and in Princess's prompt, but Pet had no pattern
for it at all — a real bug found while wiring this up).

AFTER THIS: a Command is declared ONCE, in {kingdom}_commands.py, right next
to the King tool it belongs to. Four things read that one declaration:
  1. king.py / circle_king.py   — CLI dispatch + --help text
  2. pet.py                      — natural-language matching + payload building
  3. princess.py (via prompt_princess.md injection) — "what can I type" knowledge
  4. royalguard.py               — risk tier (safe vs needs-confirmation) and
                                    which mailbox/handler to route to

Edit a *_commands.py file → all four are correct on next process start
(CLI tools) or next `reload` (Pet/Princess, no restart needed).

TWO KINDS OF COMMAND
---------------------
MAILBOX — the command's whole job is "write one JSON order into the
          kingdom's mailbox". `build(args)` returns that dict. The SAME
          function is called by the CLI tool's cmd_* wrapper AND by RoyalGuard —
          there is exactly one implementation, not two that have to be kept
          in sync by hand.

LOCAL   — the command reads/writes something on this machine directly
          (a CSV file with a dedup ledger, a sqlite DB via Journal or
          CircleMonk, an async multi-step flow). These are declared here for
          documentation / CLI-help / Princess-knowledge purposes, but Pet
          routes them to a named RoyalGuard method (`handler=`) rather than
          building a payload herself — because "read another kingdom's DB
          file directly" is a real privilege decision, not a template
          substitution, and shouldn't happen implicitly just because a
          manifest entry exists. See PRINCESS_HANDOFF_NOTES at the bottom.
"""
from __future__ import annotations

import os
import time
import logging
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional

logger = logging.getLogger(__name__)

# Wait window before retrying a command set that did not resolve.
# See the note in LazyRegistry's _resolve: without it, an item declared but not
# yet deployed costs a failed import for every message in chat.
RETRY_COOLDOWN_SEC = float(os.environ.get("MANIFEST_RETRY_COOLDOWN_SEC", "60"))


class Kind(str, Enum):
    MAILBOX = "mailbox"
    LOCAL = "local"


class Risk(str, Enum):
    SAFE = "safe"
    CONFIRM = "confirm"


BuildFn = Callable[..., Optional[dict]]


class CommandError(Exception):
    """Raised by a build() function for a specific, user-facing usage problem
    (missing subject, file not found, file outside the allowed folder...).
    Distinct from returning None (= "no args given, show generic usage")."""



@dataclass(frozen=True)
class Command:
    name: str                          # unique within its kingdom, e.g. "job", "box create"
    verb: str                          # the leading word(s) typed to invoke it, e.g. "job", "box create"
    kind: Kind = Kind.MAILBOX
    order_type: Optional[str] = None   # value written into order["type"] — documentation only, build() is authoritative
    # MAILBOX only. Signature: build(args: list[str], trust_paths: bool = False) -> dict | None
    #   Return None            -> bad/empty usage, caller shows `usage`.
    #   Raise CommandError(m)  -> bad usage with a SPECIFIC reason, caller shows `m`.
    #   trust_paths=True is passed ONLY by the CLI tool (a human typed the path
    #   at a real terminal). Pet always calls with trust_paths=False, so
    #   any command that reads a local file (e.g. --data) must restrict itself
    #   to a known-safe folder (e.g. the drop dir) when trust_paths is False,
    #   instead of trusting an arbitrary path that arrived as chat text.
    build: Optional[BuildFn] = None
    handler: Optional[str] = None      # LOCAL only: RoyalGuard method name Pet routes to
    risk: Risk = Risk.SAFE
    aliases: tuple = ()                # extra verbs that mean the same thing
    usage: str = ""                    # one-line usage, shown on bad args and to Princess
    princess_desc: str = ""            # what Princess tells the user this does
    reply: str = "Done."               # what Pet says back on success (MAILBOX only)
    # ── Property and precondition — two DIFFERENT things, kept apart on purpose.
    #
    # palace=True   -> the command belongs to the PALACE, not to the kingdom it is
    #                  registered in. It changes only WHERE it is LISTED: it disappears from
    #                  the kingdom's princess_block()/cli_help() and shows up in
    #                  palace_block(). Routing does not change by a single line:
    #                  it stays registered where it is, and RoyalGuard runs it as
    #                  before. It exists because 'help' must show the Palace's commands
    #                  and NOT the 36 of the two kingdoms (those sit behind
    #                  'k1 list' / 'k2 list').
    #
    # needs_mail=False -> the command does NOT touch the kingdom's mailbox,
    #                  so _dispatch_local must not insist that that kingdom
    #                  be configured. Without this, 'recruit_scan' — which
    #                  queries the providers and writes a local file, and knows nothing
    #                  about K2 — was refused with "k2 non configurato" just
    #                  because it is registered there. Same for 'list', which
    #                  just prints a listing.
    #
    # They are separate because they do NOT coincide: recruit_scan belongs to the Palace
    # (palace=True) but really does write an order into K2's mail, so
    # needs_mail stays True. Merging them into one flag would make that
    # order get written to a fallback folder nobody reads, with no error.
    # ⚠ 28/08 — the example here used to be `recruit_data`, which went out with item 114. The
    # role was taken by `recruit_scan`, which that day went from LOCAL to
    # order: the distinction between the two flags did not lose its live case, it
    # changed tenant. And it still has one on the other side — `incoming` is
    # palace=True with needs_mail=False.
    palace: bool = False
    needs_mail: bool = True

    def matches_verb(self, parts: list) -> Optional[list]:
        """If `parts` (already-lowercased tokens) starts with this command's verb
        or an alias, return the remaining args. Else None."""
        for v in (self.verb, *self.aliases):
            vparts = v.split()
            if [p.lower() for p in parts[:len(vparts)]] == vparts:
                return parts[len(vparts):]
        return None


@dataclass(frozen=True)
class Kingdom:
    key: str                   # "k1", "k2", ... — also the prefix typed to force-route ("k2 job x")
    label: str                 # human label, e.g. "Circle Kingdom"
    commands: list
    mail_dir_env: str          # MANUAL OVERRIDE var, e.g. "K2_MAIL_DIR" — fallback only, see
                                # resolve_mail_dir(). Prefer source_env_var below; this exists for
                                # when the kingdom's own env file isn't reachable from Pet's
                                # process (e.g. a future split into separate containers).
    mail_dir_default: str      # default if nothing else resolves (only meaningful when default=True)
    default: bool = False      # bare (unprefixed) ambiguous verbs resolve here
    source_env_var: Optional[str] = None
    # Name of the var in .env.princess that holds the PATH to this kingdom's
    # OWN env file (e.g. "K2_ENV_FILE" -> "/workspaces/Kingdom/.env.k2").
    # resolve_mail_dir() reads ONLY source_mail_var out of that file via
    # dotenv_values() — a read-only parse that never touches os.environ —
    # so Pet's process never inherits that kingdom's other vars
    # (secrets included), and the mail dir can never silently go stale the
    # way a hand-copied value can (this exact staleness happened once
    # already: K2's real mail dir changed and the manual copy in
    # .env.princess wasn't updated, and nothing caught it).
    source_mail_var: str = "KINGDOM_MAIL_DIR"

    def by_name(self, name: str):
        """Direct lookup by Command.name — used by CLI wrappers, which already
        know exactly which command they are (unlike Pet, which has to
        match free text)."""
        for c in self.commands:
            if c.name == name:
                return c
        return None


def resolve_mail_dir(kd: Kingdom) -> Optional[str]:
    """
    Resolve a kingdom's real mail dir. Preference order:
      1. Read directly from the kingdom's OWN env file (source_env_var points
         at it) — always current, can't go stale, no secrets inherited.
      2. A manually-set override var directly in Pet's own env
         (mail_dir_env) — fallback for when #1 isn't reachable.
      3. The kingdom's hardcoded default — only meaningful for the default
         kingdom (K1), which has always had a working zero-config path.
    Returns None if nothing resolves (a non-default kingdom with neither its
    source file nor an override configured — genuinely "not set up yet").
    """
    if kd.source_env_var:
        path = os.environ.get(kd.source_env_var)
        if path and os.path.exists(path):
            try:
                from dotenv import dotenv_values
                values = dotenv_values(path)  # read-only — never touches os.environ
                v = values.get(kd.source_mail_var)
                if v:
                    return v
            except Exception as e:
                logging.getLogger("kingdom_manifest").warning(
                    f"[{kd.key}] couldn't read {kd.source_mail_var} from {path}: {e}"
                )
    v = os.environ.get(kd.mail_dir_env)
    if v:
        return v
    return kd.mail_dir_default if kd.default else None


def check_mail_dir_collisions(registry: "Registry") -> list:
    """
    Resolve every registered kingdom's mail dir and flag any two that
    resolve to the IDENTICAL path — two kingdoms must never share a private
    mailbox; if they do, each daemon can end up reading orders meant for the
    other. Returns a list of human-readable collision descriptions (empty if
    none). Doesn't raise — caller decides whether to log, warn, or refuse.
    """
    resolved: dict = {}
    collisions = []
    for kd in registry.all():
        path = resolve_mail_dir(kd)
        if not path:
            continue
        norm = os.path.normpath(os.path.abspath(path))
        if norm in resolved:
            other = resolved[norm]
            collisions.append(
                f"{kd.key} and {other} both resolve to the same mail dir: {path}"
            )
        else:
            resolved[norm] = kd.key
    return collisions


# ═══════════════════════════════════════════════════════════════════════════
# COMMAND_SETS — the only table of the command sets that exist
# ═══════════════════════════════════════════════════════════════════════════
# ONE manifest (this file: Command, Kingdom, Registry), N command sets (one
# module per kingdom/target, each exposing KINGDOM).
#
# BEFORE this table, adding a command set meant touching
# FIVE files, each with its own hand-wired registry:
#     pet.py, princess.py, royalguard.py   import + register(), in pairs
#     circle.py                            MANIFEST_REGISTRY, a dict of its own
#     prince.py                            direct import of k1_commands
# and every omission failed SILENTLY: the Princess did not show the
# command, or Pet did not route it, or the Oracle did not see it, or the Prince
# did not validate it. None of the four raised an error.
#
# NOW: one line here, and that is it. Whoever consumes it never changes again.
#
# The value is the MODULE NAME, not the module: resolution is lazy
# (see LazyRegistry). With 100+ items this is what keeps startup
# instant and isolates failures — a broken command set makes that one
# item unavailable, not the startup of everyone.
COMMAND_SETS: dict = {
    "k2": "k2_commands",
    # This table is for kingdoms. A program to command that is not a kingdom is a LINK: it is
    # declared in CIRCLE_LINKS (circle_links.py), never here — a key of this table is
    # refused as a link's name.
}


# ── The PALACE's commands ─────────────────────────────────────────────────────
# The pure "meta" ones: they belong to no kingdom, go through no
# manifest, generate no order. They used to live in _META_COMMANDS inside
# pet.py, that is, in a place nobody else could read — and that is exactly
# why the Princess did not know that her premium command existed:
# the kingdoms block goes into her prompt, and that block did not contain them.
#
# They live here, next to COMMAND_SETS, because this is the place that pet.py,
# princess.py *and* the voice filter (princess_speech.py) can all
# read without importing each other. That makes three readers, hence a single list.
#
# This is also the home of whatever the Palace will do that belongs to
# no kingdom: add a line here and it shows up in 'help', in the Princess's
# prompt and in the filter's validation, all at once.
PALACE_META: dict = {}   # the Palace is not part of this repository


def parse_targets(raw) -> set:
    """CSV of target keys -> normalized set (lowercase, no
    spaces). The ONLY parser, and it lives here because this is the place that both
    circle.py and circle_monk.py can import without crossing each other.

    It used to exist in TWO copies: circle_monk.box_may_target (the delivery
    gate, Prince side) and Circle.__init__ (the gate for what gets
    shown). They matched character for character, but they were exactly the
    double copy that the comments of the two gates claimed to have
    eliminated — and a permission rule read in two places is a rule that
    can diverge in two places.
    """
    if raw is None:
        return set()
    if isinstance(raw, (list, tuple, set)):
        parts = [str(t) for t in raw]
    else:
        parts = str(raw).split(",")
    return {t.strip().lower() for t in parts if t.strip()}


class Registry:
    """Holds every registered kingdom. One instance shared by Pet/Princess/RoyalGuard."""

    def __init__(self):
        self._kingdoms: dict = {}
        self._order: list = []

    def register(self, kingdom: Kingdom) -> None:
        """GUARANTEE 1 — duplicate key = loud error.

        It used to be `self._kingdoms[key] = kingdom`: the last one won, in
        silence. With two kingdoms it did not happen; with 100+ a duplicate is certain, and
        a duplicate on a key that decides permissions is the worst thing
        that can happen — the box believes it is talking to kingdom A and talks to B.
        Better a startup that refuses to start than a routing that
        picks the wrong target without saying so.
        """
        existing = self._kingdoms.get(kingdom.key)
        if existing is not None and existing is not kingdom:
            raise ValueError(
                f"chiave di regno duplicata: '{kingdom.key}' e' gia' "
                f"registrata ({existing.label}) e verrebbe sostituita da "
                f"{kingdom.label}. Le chiavi decidono i permessi: due regni "
                f"non possono condividerne una."
            )
        if existing is kingdom:
            return                       # re-registration of the same one: no-op
        self._kingdoms[kingdom.key] = kingdom
        self._order.append(kingdom.key)

    def get(self, key: str) -> Optional[Kingdom]:
        return self._kingdoms.get(key)

    def all(self) -> list:
        """The registered kingdoms, in registration order.

        ONE single read of each attribute, and a missing key is skipped.
        This is not generic caution: without it, this method **raises** — reproduced
        on 03/08, `KeyError: 'k2'` in about a second with a reader and a writer
        on two threads. `invalidate()` removed from `_kingdoms` before
        `_order`, and in between there is a key that is in the list and
        not in the dictionary.

        Two separate reads of `self._order` and `self._kingdoms` would have the
        same flaw even with a correct invalidate: taking them once
        means working on ONE pair, not on two different instants.

        INVARIANT, valid for anyone who touches the two attributes:
        **`_order` must never contain a key that is absent from `_kingdoms`.**
        So you ADD dictionary-first-list-after (see `register`) and you
        REMOVE list-first-dictionary-after (see `invalidate`). Said once
        here because the two places that must respect it are far apart, and one
        of the two violated it."""
        ordine = self._order
        regni = self._kingdoms
        return [regni[k] for k in ordine if k in regni]

    def default_kingdom(self) -> Optional[Kingdom]:
        # 03/08 (external audit) — ONE snapshot, not three looks. Before:
        # `self.all()` in the for, then `self.all()[0] if self._order` — that is, two
        # calls plus a read of `_order` at different instants, a screen away
        # from the invariant that forbids it. The window was minimal
        # (an invalidate() between the check and the indexing -> IndexError),
        # but it was EXACTLY the class of §15, just closed: correctness that
        # depends on who else is running. A list taken once is still
        # by construction.
        tutti = self.all()
        for kd in tutti:
            if kd.default:
                return kd
        return tutti[0] if tutti else None

    def _ambiguous_first_words(self) -> set:
        """First words of a verb that appear in more than one kingdom.
        e.g. both K1 and K2 have a 'job' and a 'note' command — those need
        an explicit 'k2 ...' prefix to reach the non-default kingdom.
        Verbs unique to one kingdom (main, kid, elder, hermit, box...)
        match bare regardless of which kingdom owns them."""
        seen: dict = {}
        for kd in self.all():
            for c in kd.commands:
                first = c.verb.split()[0]
                seen.setdefault(first, set()).add(kd.key)
        return {w for w, kds in seen.items() if len(kds) > 1}

    def find_command(self, kingdom_key: str, parts: list):
        """Longest-verb-first match within one kingdom. Returns (Command, args) or (None, [])."""
        kd = self.get(kingdom_key)
        if not kd:
            return None, []
        for c in sorted(kd.commands, key=lambda c: -len(c.verb.split())):
            rest = c.matches_verb(parts)
            if rest is not None:
                return c, rest
        return None, []

    def match(self, text: str):
        """
        Parse free text into (Kingdom, Command, args).
        Returns (None, None, []) on no match at all.
        Returns (Kingdom, None, args) if a kingdom prefix was recognized but
        no command under it matched — caller should show that kingdom's help,
        not the generic "didn't understand" quip.
        """
        text = (text or "").strip()
        if not text:
            return None, None, []
        parts = text.split()
        head = parts[0].lower()

        # 1. explicit kingdom prefix: "k2 job x"
        # get(head) and NOT `head in self._kingdoms`: on a LazyRegistry the dict
        # is empty until something resolves, so the explicit prefix
        # was ignored on the FIRST message and worked from the second (step
        # 2 had warmed the cache as a side effect). Today the launcher's
        # startup order masks it — RoyalGuard calls all()
        # at init — but making match()'s correctness depend on a side
        # effect of another component is exactly the kind of
        # coupling that surfaces the day that order changes.
        # On the base Registry get() is identical to before; on the Lazy one it resolves, and
        # RETRIES an item that failed earlier.
        kd = self.get(head)
        if kd is not None:
            cmd, args = self.find_command(head, parts[1:])
            return kd, cmd, args

        # 2. bare text — unambiguous verbs resolve to whichever kingdom owns
        #    them; verbs that exist in >1 kingdom only match the default one.
        ambiguous = self._ambiguous_first_words()
        for kd in self.all():
            cmd, args = self.find_command(kd.key, parts)
            if cmd is None:
                continue
            first = cmd.verb.split()[0]
            if first in ambiguous and not kd.default:
                continue
            return kd, cmd, args
        return None, None, []

    # ---- rendering for Princess / --help ----

    def princess_block(self) -> str:
        """Markdown block listing every command across every kingdom, grouped
        by kingdom. Injected into Princess's system prompt at load/reload time.
        Only shows a kingdom prefix on commands that actually NEED one to
        match (i.e. their verb collides with another kingdom's) — matches
        exactly what match() accepts, so Princess never teaches a prefix that
        isn't required or omits one that is."""
        ambiguous = self._ambiguous_first_words()
        lines = []
        for kd in self.all():
            lines.append(f"### {kd.label}")
            for c in kd.commands:
                if c.palace:
                    continue      # listed in palace_block(), not here
                first = c.verb.split()[0]
                needs_prefix = (first in ambiguous) and not kd.default
                prefix = f"{kd.key} " if needs_prefix else ""
                usage = c.usage or c.verb
                lines.append(f"- `{prefix}{usage}` — {c.princess_desc or c.name}")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def cli_help(self, kingdom_key: str) -> str:
        kd = self.get(kingdom_key)
        if not kd:
            return ""
        lines = [f"{kd.label} — comandi disponibili:"]
        for c in kd.commands:
            if c.palace:
                continue          # not a command of this kingdom: see 'help'
            usage = c.usage or c.verb
            if c.princess_desc:
                lines.append(f"  {usage} — {c.princess_desc}")
            else:
                lines.append(f"  {usage}")
        return "\n".join(lines)

    def palace_commands(self) -> list:
        """The Commands marked palace=True, in whichever kingdom they are registered.
        They stay registered where they are — this changes only where they are
        LISTED. See the comment on the `palace` field in Command."""
        return [c for kd in self.all() for c in kd.commands if c.palace]

    def palace_block(self) -> str:
        """The Palace block: the pure metas + the commands marked palace=True.
        It is what 'help' prints in place of the 36 commands of the two kingdoms, and it is
        what goes into the Princess's prompt together with the kingdoms
        block — so she also knows about her own commands, not just those of others."""
        lines = ["### Palazzo"]
        for c in self.palace_commands():
            lines.append(f"- `{c.usage or c.verb}` — {c.princess_desc or c.name}")
        for cmd, desc in PALACE_META.items():
            lines.append(f"- `{cmd}` — {desc}")
        lines.append("")
        lines.append("I comandi dei due regni NON sono qui: scrivi `k1 list` "
                      "oppure `k2 list` per l'elenco di ciascuno.")
        return "\n".join(lines) + "\n"

    def known_command_verbs(self) -> set:
        """First word of every valid command: the kingdom keys (k1/k2), the
        first word of every verb and alias of every kingdom, and the Palace's metas.
        It serves the Princess's voice filter to tell "this is
        a badly written command" from "this is normal prose" — see
        princess_speech.py."""
        out = {kd.key for kd in self.all()}
        for kd in self.all():
            for c in kd.commands:
                for v in (c.verb, *c.aliases):
                    if v:
                        out.add(v.split()[0].lower())
        # Same unpacking as princess_speech._palace_names: a key
        # like 'exit / quit / bye' is ONE list item
        # but several commands. Before, only the first word of the whole key was
        # taken: 'quit' and 'bye' were left out
        # (audit 2026-08-02, A5 — a partly pre-existing defect).
        for m in PALACE_META:
            for part in m.split("/"):
                part = part.strip()
                if part:
                    out.add(part.split()[0].lower())
        return out


class LazyRegistry(Registry):
    """Registry built from COMMAND_SETS, which imports a command set only
    when it is really needed.

    Why lazy: the consumers do not want the same things. The Circle (and, until
    31/10, the Prince) wants ONE per key (to show the manifest, to validate a
    command); Pet, the Princess and RoyalGuard want ALL of them (to route
    free text, to print the listing). With eager import — which
    everyone but the Circle did — 100 command sets cost 100 imports
    at startup for everyone, even for those who use one.

    GUARANTEE 2 — a broken item is unavailable BY ITSELF. A command set that
    does not import, or does not expose KINGDOM, or whose key does not match
    the one declared here, is skipped with a log: it does not bring down the startup
    of the other 99 nor of the process that queries it.

    The key consistency check is about security, not form: the boxes'
    permissions are written with the key of the TABLE. If the module
    called itself something else on its own, a permission given for 'k1'
    would authorize a kingdom that goes by a different name. Better not to load it.
    """

    def __init__(self, command_sets: Optional[dict] = None,
                 retry_cooldown_sec: Optional[float] = None):
        super().__init__()
        self._table: dict = dict(command_sets if command_sets is not None else COMMAND_SETS)
        self._failed: dict = {}      # key -> reason, for diagnostics
        self._failed_at: dict = {}   # key -> when, for the backoff
        self._all_loaded = False
        self._retry_cooldown = (RETRY_COOLDOWN_SEC if retry_cooldown_sec is None
                                else retry_cooldown_sec)

    @property
    def table(self) -> dict:
        """Copy of the key -> module name table. Public accessor:
        outside callers must not read _table."""
        return dict(self._table)

    # ── risoluzione ────────────────────────────────────────────────────────
    def _resolve(self, key: str) -> Optional[Kingdom]:
        """Imports and registers a single command set. Never raises."""
        cached = self._kingdoms.get(key)
        if cached is not None:
            return cached
        module_name = self._table.get(key)
        if module_name is None:
            return None
        # BACKOFF on an item that already failed recently.
        # Without it, an item declared in COMMAND_SETS but not yet deployed
        # (a NORMAL scenario during a rollout: the table is made to
        # grow before the modules) cost a failed importlib on EVERY
        # call of all() — and all() is on the hot path, because
        # pet.match_command -> _ambiguous_first_words calls it for every
        # message in chat, even for messages that have nothing to
        # do with that client. The cost added up linearly with ALL the
        # traffic.
        # The retry stays (self-healing after a failure that cleared is the
        # reason _all_loaded no longer freezes), but it becomes
        # periodic instead of at every look: inside the window the cost is
        # a float comparison, not an import.
        last = self._failed_at.get(key)
        if last is not None and (time.monotonic() - last) < self._retry_cooldown:
            return None
        try:
            import importlib
            mod = importlib.import_module(module_name)
        except Exception as e:
            self._failed[key] = f"import fallito: {type(e).__name__}: {e}"
            self._failed_at[key] = time.monotonic()
            logger.warning(f"[MANIFEST] command set '{key}' ({module_name}) non caricabile: {e}")
            return None
        kd = getattr(mod, "KINGDOM", None)
        if kd is None:
            self._failed[key] = "il modulo non espone KINGDOM"
            self._failed_at[key] = time.monotonic()
            logger.warning(f"[MANIFEST] '{module_name}' non espone KINGDOM — voce '{key}' ignorata")
            return None
        if getattr(kd, "key", None) != key:
            self._failed[key] = f"chiave incoerente: il modulo dichiara '{getattr(kd, 'key', None)}'"
            self._failed_at[key] = time.monotonic()
            logger.error(
                f"[MANIFEST] '{module_name}' dichiara key='{getattr(kd, 'key', None)}' ma "
                f"in COMMAND_SETS sta sotto '{key}' — voce IGNORATA. I permessi "
                f"delle box usano la chiave della tabella: due nomi diversi per lo "
                f"stesso regno sono un permesso dato al bersaglio sbagliato."
            )
            return None
        try:
            self.register(kd)
        except ValueError as e:
            self._failed[key] = str(e)
            self._failed_at[key] = time.monotonic()
            logger.error(f"[MANIFEST] {e}")
            return None
        # Success: the previous failure is no longer true. Without this
        # line failures() — that is, the tool that answers "which
        # items do not resolve?", which GUARANTEE 3 queries — kept
        # reporting forever a transient failure that had long cleared. Same
        # class as the "box info that lies": a diagnostic tool that says
        # the false is worse than one that is not there.
        self._failed.pop(key, None)
        self._failed_at.pop(key, None)
        return kd

    def get(self, key: str) -> Optional[Kingdom]:
        return self._resolve(key) if key else None

    def all(self) -> list:
        """All the resolvable command sets, in table order."""
        if not self._all_loaded:
            for key in self._table:
                self._resolve(key)
            # _all_loaded only if ALL of them resolved: marking it anyway
            # meant that a transient startup failure (a command set
            # momentarily not importable) excluded that kingdom from all()
            # — and therefore from match(), from the Princess's listing, from everything —
            # until restart, even after the cause had cleared.
            self._all_loaded = not self._failed
        return super().all()

    def invalidate(self, key: Optional[str] = None) -> None:
        """Throws away the cached Kingdom object for `key` (or for all), so
        the next get() rebuilds it from the module.

        It serves the "reload without restart" that Pet, the Princess and K2's Dragon (until 31/10 the Prince)
        all three promise: after an importlib.reload() of the commands
        module, the MODULO.KINGDOM attribute points to the new object, but this
        registry still holds the old one — _resolve() checks the cache
        first. Without this method the reload would reload the file and the
        K2 Dragon would keep reading the old commands, in
        silence: the worst case is a command just added to K1 that
        gets discarded as unknown.

        A note on why re-register() is not enough: GUARANTEE 1 refuses a
        key already present with a different object — and rightly so, it is
        the protection against two kingdoms with the same key. Invalidating
        FIRST is the only correct way to replace, and it makes explicit that
        we are replacing, not adding.
        """
        # Union of resolved and FAILED: iterating only over _kingdoms, a key
        # never resolved successfully stayed marked as failed forever —
        # invalidate() did not touch it and _resolve() would only have gone through it again
        # to hit the same error.
        keys = [key] if key else list(set(self._kingdoms) | set(self._failed))
        # 03/08 — §15 closed. Before, these lines EMPTIED IN PLACE:
        #
        #     for k in keys:
        #         self._kingdoms.pop(k, None)
        #         ...
        #         if k in self._order: self._order.remove(k)
        #
        # Two real defects, not hypotheses. (a) It removed from `_kingdoms` BEFORE
        # `_order`, and in that window `all()` did
        # `self._kingdoms[k] for k in self._order` on a key that was in the
        # list and not in the dictionary: **KeyError**. Reproduced in ~1s with
        # a reader and a writer on two threads. (b) A reader that was
        # iterating `_kingdoms` while the loop did `pop` got
        # "dictionary changed size during iteration".
        #
        # Now the new state is BUILT and REPLACED, instead of
        # emptying the live one: a reader finds the old pair or the new one,
        # never one halfway. It is what the note below prescribed,
        # applied now instead of "if one day".
        #
        # THE ORDER OF THE TWO ASSIGNMENTS IS THE FIX, not a detail.
        # `_order` FIRST: a reader in the instant in between sees the NEW list
        # (shorter) and the OLD dictionary (richer) — that is, a superset,
        # which the invariant allows. Swapping them recreates exactly
        # the KeyError that is being removed.
        da_togliere = set(keys)
        self._order = [k for k in self._order if k not in da_togliere]
        self._kingdoms = {k: v for k, v in self._kingdoms.items()
                          if k not in da_togliere}
        self._failed = {k: v for k, v in self._failed.items()
                        if k not in da_togliere}
        # The backoff too: invalidate() is an EXPLICIT request to
        # re-read (a reload, a deploy that just finished). Whoever calls it
        # must not wait for the window.
        self._failed_at = {k: v for k, v in self._failed_at.items()
                           if k not in da_togliere}
        self._all_loaded = False

    def reload_all(self) -> list:
        """Re-reads from disk EVERY module of COMMAND_SETS already imported, then
        invalidates the registry. Returns the keys actually reloaded.

        It lives here and not in the Prince because it is not a K1 matter: the
        Prince reloaded only `k1_commands` — the last "k1" hardwired into a
        by-now multi-target path — and for all the other keys
        the invalidation was cosmetic, re-resolving the same object from a
        module that was never re-read.

        Fail-open per item: a file with a syntax error leaves the old
        (working) module in memory and does not prevent the others from
        reloading — never a crash over an error in a file that another
        kingdom owns.

        CONCURRENCY — done on 03/08, no longer postponed (DA_FARE §15). The note
        here used to say "if one day the reload can overlap with serving,
        this is the function that must be protected — by building a new
        dictionary and replacing it in one stroke". Done: `invalidate()`
        REPLACES the four containers instead of emptying them in place, and
        `all()` takes a single pair of references. The defect was not
        hypothetical — `all()` **raised** `KeyError`, reproduced with a reader
        and a writer on two threads.

        Why not wait for the endpoint: the postponement rested on "today the
        reload comes only from Pet's REPL or K2's `reload_manifest` (the Prince, until 31/10), both
        single-threaded". That is correctness that depends on WHO calls, that is, the
        same class of coupling that produced the match() bug on the
        cold registry. The condition that voids it — an endpoint, a watcher
        on the filesystem, a service thread — would be introduced by someone who
        reads this method's signature, not this comment.

        THE LIMIT, declared. This does NOT make `LazyRegistry` thread-safe in
        general, and there is no lock. Still possible: two threads that
        resolve the same key together (harmless — `importlib` returns
        the same module and `register()` is a no-op on the same object), and a
        `reload_all()` concurrent with another `reload_all()` (not harmless: the
        second may reload halfway). What was needed was the absence of a broken state
        during a reload, and that is there. A lock is another decision, with
        another cost — and this module is imported by all three kingdoms.
        """
        import importlib, sys as _sys
        done = []
        for key, module_name in self._table.items():
            mod = _sys.modules.get(module_name)
            if mod is None:
                continue          # never imported: the next get() will do it
            try:
                importlib.reload(mod)
                done.append(key)
            except Exception as e:
                logger.warning(
                    f"[MANIFEST] reload di '{module_name}' ({key}) fallito: {e} "
                    f"— resta la versione in memoria")
        self.invalidate()
        return done

    # ── diagnostica ────────────────────────────────────────────────────────
    def declared_keys(self) -> list:
        """The keys declared in the table, resolvable or not."""
        return list(self._table)

    def failures(self, probe: bool = True) -> dict:
        """Declared items that do not resolve, with the reason. Used by the
        GUARANTEE 3 test: every row of the table must resolve.

        probe=False to read the state without attempting resolutions — useful for
        a diagnostic that does not want to pay for (nor reset) the backoff.
        """
        if probe:
            self.all()
        return dict(self._failed)


# The shared registry. ONE, for the whole project: Circle, Princess, Pet,
# RoyalGuard (until 31/10 the Prince too). Building it imports nothing — the first
# get()/all() does.
SHARED = LazyRegistry()


# ---------------------------------------------------------------------------
# small shared helpers for build() functions
# ---------------------------------------------------------------------------

def extract_flags(args: list, value_flags: tuple = (), bool_flags: tuple = ()):
    """
    Pull --flag value / -f value / --flag pairs out of an arg list, in any
    order, the same way king.py's/circle_king.py's own `while i < len(args)`
    loops already did — generalized so build() functions don't each
    reimplement it.

    value_flags: tuples of (long, short, dest) e.g. ("context","c","ctx")
    bool_flags:  tuples of (long, short, dest) e.g. ("kingdom","k","kingdom_flag")

    Returns (remaining_args: list[str], values: dict[dest, str|bool]).
    Remaining args are the free-text tokens with all recognized flags removed,
    in original order — join with a single space to recover the "subject".
    """
    values = {dest: False for (_, __, dest) in bool_flags}
    remaining = []
    i = 0
    n = len(args)
    long_map = {f"--{long}": dest for (long, short, dest) in value_flags}
    short_map = {f"-{short}": dest for (long, short, dest) in value_flags if short}
    blong_map = {f"--{long}": dest for (long, short, dest) in bool_flags}
    bshort_map = {f"-{short}": dest for (long, short, dest) in bool_flags if short}
    while i < n:
        a = args[i]
        if a in long_map or a in short_map:
            dest = long_map.get(a, short_map.get(a))
            if i + 1 < n:
                values[dest] = args[i + 1]
                i += 2
                continue
            i += 1
            continue
        if a in blong_map or a in bshort_map:
            dest = blong_map.get(a, bshort_map.get(a))
            values[dest] = True
            i += 1
            continue
        remaining.append(a)
        i += 1
    return remaining, values
