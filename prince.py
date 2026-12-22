"""
prince.py — K2's viceroy: the bridge between a circle and the programs K2 is LINKED to (dafare 273).

It came back on 20/12/2026 (the King, 19/12: "the bridge was to be closed, the k1 not the k2 side, that one must
remain"). Until 31/10 the other end of the bridge was K1. It is not any more, and it never will be
from here: the kingdoms connect to the Empire, not to each other.

THE RULE EVERYTHING ELSE FOLLOWS FROM
  The Prince knows only the links declared in CIRCLE_LINKS (circle_links.py). It never reads
  kingdom_manifest.SHARED, the registry of the kingdoms: a target is looked up among the links and
  nowhere else, so a kingdom is never a destination, whatever a catalogue entry or an old box says.
  (circle_links does resolve the kingdoms' mailboxes, when a link is checked: to keep the links'
  root away from them. That is a comparison, made there; nothing here writes where it points.)

  relay_outbound refuses a target that is not a declared, active link: never "k1", never a kingdom.

WHAT IT DOES, OUTBOUND
  relay_outbound(session) — called by the Dragon after a custom ("pro") circle. If the Oracle's verdict
  carries a command block (<<<COMMANDS>>> ... <<<END_COMMANDS>>>), each command goes through four gates,
  in this order, and the mailbox is resolved only AFTER them:
    1. the stamp   — the session was produced by circle_pro.run_pro (pro_key) and its closing turn was
                     really shown a manifest (pro_target). No stamp, no delivery: a default circle run
                     with --manifest renders the same block and still cannot deliver;
    2. the link    — the stamped target is an active link;
    3. the box     — the box the circle ran in has that target TODAY (reunions.box_targets, read again
                     at delivery: a target removed while the session ran closes it);
    4. the command — it is on the circle's whitelist (lawyer.py) and the link's own manifest builds it.
  Then the order is written into the link's SLOT, <CIRCLE_LINKS_MAIL_ROOT>/<link>/king_to_kingdom/,
  and nowhere else: the folder is derived from the link's name, and at EVERY write it is walked down
  from the root one step at a time, refusing a symlink (_write_order). The mailbox belongs to the
  linked program, a program outside the kingdoms: what it puts there must not decide where K2 writes.
  The text of the verdict never crosses. Every refusal is archived in K2's Tower (category
  prince_dispatch) with its reason; a refused command does not stop the ones after it — not even
  when what stops it is a bug of this file.

WHAT IT DOES, INBOUND (step 3b)
  relay_inbound() — called by the Dragon at every round. ONE ADMISSION comes first, the same for an
  envelope and for the Garrison's patrol: a route of ROUTES is admitted when its link is active now,
  its circle declares a trigger WITH A COOLDOWN, the Garrison watches it and its box is registered.
  A link with no admitted route is not read at all: its envelopes stay where it published them.
  For an admitted link the envelopes are taken in charge and read (_read_slot), and for each one:
    - the route is (link, kind) -> a circle of the catalogue. The envelope carries DATA and never
      chooses the circle; a kind with no route opens nothing;
    - the payload must be what that route wants (a report that is a non-empty text), checked
      BEFORE the sender's line is put on top of it;
    - the Garrison is signalled, and decides WHEN the circle opens; the request is built here
      (request_from_opening) and queued. Then, and only then, the envelope is settled.

  THE RECEIPTS, AND THE DISK (step 3c). Inside a slot K2 has a folder of its own, k2/:
      taken/     the envelope taken in charge, until the Prince has finished with it
      received/  the LIVE receipts — a queue of the Garrison may still name them: NEVER pruned
      done/      the RELEASED receipts — K2 has finished with them: pruned KEEP_DAYS after the release
      refused/   one CARD of K2 per take refused or interrupted (never the bytes): pruned likewise
      allowance/ the link's allowance: live data of government, never pruned
    - a receipt is RELEASED (its time set to now, then renamed into done/) when its envelope is
      refused before the signal, or when the Garrison gave its opening and the Prince has finished
      with it. The Garrison gives no opening it has not saved (circle_garrison._open_saved), so a
      released receipt is one no queue names; and whoever reads a receipt looks in received/ and
      then in done/, so a release that turns out wrong can be mended for KEEP_DAYS;
    - AT THE START the live receipts no queue names are released (release_at_start): what a stop
      left behind — up to the Garrison's ceiling of envelopes per admitted route;
    - nothing is taken in charge that cannot be queued (the Garrison's room is asked before every
      take), nor when what K2 wrote in the slot is at its THRESHOLD (SLOT_MAX_BYTES,
      SLOT_MAX_FILES; see _budget for what can go past it);
    - every round begins with the RECOVERY of what a round that did not finish left (_recover_slot).
  patrol() — the Garrison's round, for the admitted routes ONLY. A queue the Garrison holds for a
  circle no route feeds (k1_tower, a link that was removed) is not opened and not consumed.
  Every refusal is archived in the Tower (channel_failure) with its reason. The sender of an envelope
  is the slot it arrived in, and nothing else.

  THE RING, AND WHAT BOUNDS IT. A linked program can answer every order with an envelope, and each
  round of that ring is a paid circle. Two things always bound it: the cooldown (one circle per
  cooldown) and the spending cap of each ROLE the circle calls. A cap is kept in memory and opens
  again after its window (a day by default) AND at every restart; and it is shared by
  every circle that calls that role, so a ring that uses it up stops the other circles too until
  the window opens again. A third bound is an OPTION of the operator (the King, 20/12):
  `circle_king.py link arm <link> <N>` gives a link a finite allowance of envelopes; when it is
  used up the link is not read until it is armed again. A link that was never armed has no
  allowance: it works within the cooldown and the spending caps.

WHAT IT DOES NOT DO
  - it does not generate text and has no opinion on content: it transcribes and validates;
  - it has no fallback channel (the Docks do not come back): an order is delivered by writing it into
    the mailbox, or it is not delivered and the Tower says so;
  - it never raises towards the Dragon: a failed delivery must not turn a finished circle into a
    failed session.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import math
import logging
import os
import re
import stat
import time
import uuid
from typing import Any, Optional, Tuple

import circle_links
from kingdom_manifest import CommandError

logger = logging.getLogger("Kingdom2.Prince")

# The command block. NEUTRAL about the target on purpose: the target is decided by the circle and
# travels on the session (pro_target). With a neutral marker the model has no way to name one.
COMMANDS_MARKER_START = "<<<COMMANDS>>>"
COMMANDS_MARKER_END = "<<<END_COMMANDS>>>"
# The historical pair, still ACCEPTED when reading (an old transcript, an Oracle that saw an old
# prompt). Never emitted.
LEGACY_MARKER_START = "<<<K1_COMMANDS>>>"
LEGACY_MARKER_END = "<<<END_K1_COMMANDS>>>"
COMMANDS_MARKER_PAIRS = (
    (COMMANDS_MARKER_START, COMMANDS_MARKER_END),
    (LEGACY_MARKER_START, LEGACY_MARKER_END),
)

INBOX = "king_to_kingdom"          # the inbox every command set's mailbox uses
TOWER_CATEGORY = "prince_dispatch"

# ── the inbound half: what a linked program leaves for a circle (step 3b) ──────────────────────
TO_K2 = "to_k2"                    # <slot>/to_k2/: the link publishes envelopes here, K2 takes them
K2_DIR = "k2"                      # <slot>/k2/: K2's ALONE (0700). Nothing of the link is trusted before it is here
# The folders of the envelopes inside k2/ (step 3c, design v5):
#   taken/     the envelope taken in charge, until the Prince has finished with it
#   received/  the LIVE receipts: a queue of the Garrison may still name them      NEVER pruned, at any age
#   done/      the RELEASED receipts: K2 has finished with them, they stay as proof  pruned 30 days after the release
#   refused/   one CARD written by K2 for every take refused or interrupted         pruned 30 days after
TAKEN, RECEIVED, DONE, REFUSED = "taken", "received", "done", "refused"
ALLOWANCE = "allowance"            # <slot>/k2/allowance/: the link's allowance of envelopes, when it is armed
PRIVATE_MODE = 0o700
INBOUND_CATEGORY = "channel_failure"
MAX_ENVELOPE_BYTES = 1 << 20       # counted on what is READ, never on what the file says its size is
MAX_FUSED_BYTES = MAX_ENVELOPE_BYTES   # what ONE circle reads, however many reports waited for it
MAX_ENVELOPES_PER_ROUND = 50       # per link, per round of the Dragon: the rest waits for the next round
MAX_SCANNED_PER_ROUND = 1000       # entries of to_k2/ looked at per round, whatever they are
# THE DISK, per slot: a THRESHOLD on what K2 itself wrote in received/, done/ and refused/ (every
# regular file there, whatever its name). At or over it nothing more is taken in charge. It is a
# threshold and not a maximum to the byte: what can go past it is written in _budget().
# Starting numbers: there are no data on the real load yet.
SLOT_MAX_BYTES = 512 << 20
SLOT_MAX_FILES = 20000
CARD_MAX_BYTES = 4096              # a card of refused/: who, why, how many bytes, when. Never the bytes refused
KEEP_DAYS = 30.0                   # how long a released receipt and a card are kept (the Librarian's default too)
MAX_KEEP_DAYS = 36500.0            # the most a number of days can be (a hundred years): a CHOICE, not a limit of
#                                    the arithmetic — what it keeps out for good is inf, which int() cannot take


def days_or_none(value) -> Optional[float]:
    """A number of days a slot keeps what K2 has finished with — finite, from 0 to MAX_KEEP_DAYS — or
    None for anything else (a NaN, a negative, an infinity, a bool, a text that is not a number, an
    integer too large to be a float: float(10**400) raises OverflowError — found by the Lab's review
    of this code, 21/12: until then it came out of here, of the setter and of the hook that «never raises»).
    ONE rule for every road the days come by (21/12, C1 of the review of the 3c code): the
    Librarian's hook, the days the Dragon gives the Prince, `link clear`. When in doubt nothing is
    pruned: a number that is not one is not «zero days»."""
    if isinstance(value, bool):
        return None
    try:
        days = float(value)
    except Exception:
        # EVERYTHING float() raises: a TypeError, a ValueError, an OverflowError — and whatever the
        # `__float__` of an object raises (round 6, the Lab's review: only the three were caught,
        # and the fourth came out of the hook that «never raises»).
        return None
    if math.copysign(1.0, days) < 0:
        # A NEGATIVE number is not a number of days, and that includes the ones that round to
        # zero: float("-1e-400") is -0.0, and 0 <= -0.0 is True — `link clear --older-than
        # -1e-400` meant «all» (21/12, round 5, found by Freya's reading).
        return None                                      # ONE rule for «negative»: the sign, zero included
    return days if days <= MAX_KEEP_DAYS else None           # a NaN too: every comparison with it is False


def _printable(name: str) -> str:
    """A name as it can be written anywhere — a log, the Tower's JSON. A file name that is not
    UTF-8 reaches Python as a text with surrogates (os.scandir), and such a text cannot be
    encoded: the Tower's write failed, and the refusal of an envelope that had left to_k2/ was
    in no entry (round 6, the Lab's review). Each such byte becomes its escape (`\\udcff`), and a
    name that is UTF-8 is not touched. NOT ENOUGH, ALONE, TO KEEP TWO NAMES APART: the byte 0xff
    and the six characters `\\udcff` typed in a name give the same text (round 7). Where a name
    comes from a linked program — refuse(), in _read_slot — its backslashes are doubled first
    (_published): there, two different names are two different texts."""
    return name.encode("utf-8", "backslashreplace").decode("utf-8")


def _published(name: str) -> str:
    """The name a linked program gave a file, as a text that can be written and that no OTHER name
    gives: every backslash doubled, then _printable. A name an envelope may have holds no
    backslash and is not touched."""
    return _printable(name.replace("\\", "\\\\"))


def shown(value) -> str:
    """A value as a refusal names it: its repr, short, and it NEVER raises. repr() of an integer of
    more than 4300 digits raises ValueError — so the line that said «10**5000 is not a number of
    days» raised out of the setter and of the hook that «never raises», one line after the check
    that had refused the value (21/12, found by the Lab's review)."""
    try:
        text = repr(value)
    except Exception as e:
        text = f"<{type(value).__name__} that cannot be shown: {type(e).__name__}>"
    return text if len(text) <= 80 else text[:77] + "..."
PRUNE_FULL_EVERY_S = 600.0         # a slot that is full is pruned by age at most this often
NAMES_IN_TOWER = 20                # names carried by one entry of the Tower; the rest is a number
TOWER_SLUG_CHARS = 80              # where the Tower cuts a slug (circle_tower._safe_slug), and it MERGES by slug
SAID_NAMES_MAX = 10000             # refusals said once per FILE NAME that one Prince remembers (then all forgotten)
# (link, kind) -> the key of the circle in the catalogue (circle_pro.CATALOGO). ONE row today. The
# table is code on purpose: an envelope cannot add a row, and a new route is a line a person writes.
ROUTES = {("outpost", "report"): "outpost_report"}


def _report_text(payload: dict) -> bool:
    """A report is a text, not blank, that can be WRITTEN. `"\\ud800"` is valid JSON and gives a lone
    surrogate, which no encoding takes: such an envelope got its receipt, reached the Garrison, and
    when its batch opened the request could not be built — the whole opening was lost, the good
    reports with it, and the cooldown was spent (round 6, the Lab's review). Refused HERE, before
    the signal, as a payload the circle does not read."""
    text = payload.get("report")
    if not isinstance(text, str) or not text.strip():
        return False
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


# circle -> what its route wants in the payload. Checked before anything is put on top of the text:
# an empty report under a line that says who left it would look like a report.
PAYLOAD_OK = {"outpost_report": _report_text}
GARRISON_SOURCE = "pyramid"        # the Garrison's name for "what the linked programs send"
# They end with \Z, not with `$`: `$` also matches before a newline at the end, and "report\n" is not a kind.
_ENVELOPE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.json\Z")
_KIND = re.compile(r"^[a-z][a-z0-9_]{0,63}\Z")



class MailboxOutsideRoot(Exception):
    """The folder an order would be written in is not the link's slot under the root: a step of
    the path is a symlink. Nothing was written."""


class PrivateUnavailable(OSError):
    """<slot>/k2/ is not K2's alone (another owner, bits for the group or the others, not a folder):
    nothing of K2 goes in it, and nothing of the link is taken in charge."""


class OpeningNotBuildable(Exception):
    """An opening of the Garrison that gives no request. `unreadable` are the receipts that could
    not be read back, in received/ or in done/."""

    def __init__(self, message: str, unreadable: Tuple[str, ...] = ()):
        super().__init__(message)
        self.unreadable = tuple(unreadable)


# The first step of a slot (the link's own folder) is made by K2 and is not writable by anybody
# else: who can write there can swap the two folders under it. What the modes cannot give (the
# group of the linked program) is given by whoever installs it.
SLOT_MODE = 0o755


def _step(parent: int, name: str, mode: Optional[int] = None, create: bool = True) -> int:
    """The descriptor of the folder `name` inside the folder `parent` (a descriptor): created if
    missing, opened RELATIVE to the parent (dir_fd) and never through a symlink (O_NOFOLLOW). A
    symlink there, whoever put it, is MailboxOutsideRoot. The caller closes what it gets.
    With create=False nothing is made: a folder that is not there is FileNotFoundError (a READ —
    `link status`, `stats`, the pruning — must not leave folders behind)."""
    if create:
        try:
            if mode is None:
                os.mkdir(name, dir_fd=parent)
            else:
                os.mkdir(name, mode, dir_fd=parent)
        except FileExistsError:
            pass
    try:
        return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    except FileNotFoundError:
        raise
    except OSError as e:
        if stat.S_ISLNK(os.stat(name, dir_fd=parent, follow_symlinks=False).st_mode):
            raise MailboxOutsideRoot(f"'{name}' under the links' root is a symlink") from e
        raise                                            # a file where a folder should be, no permission


@contextlib.contextmanager
def _entered(root: str, *steps: str, create: bool = True):
    """The descriptor of the folder <root>/<steps...>, entered ONE STEP AT A TIME.

    `root` is the real path of the links' root, as circle_links.write_root() has just checked it.
    It is opened without following a symlink (a real path has none: if its last step is one now,
    it was re-pointed after the check), and every step below it goes through _step(): created if
    missing, opened relative to the step before, never through a symlink. Whatever is then read or
    written is reached through the descriptor yielded here, so a folder swapped for a symlink after
    the descent changes nothing: no path is looked up twice.

    ONE function, used by the write (_write_order) and by the read (_read_slot): the two halves of
    the bridge touch the same folders, and two copies of this walk would drift apart."""
    opened = []
    try:
        try:
            here = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError as e:
            if os.path.islink(root):
                raise MailboxOutsideRoot("the links' root is a symlink now: re-pointed after "
                                         "the check") from e
            raise
        opened.append(here)
        for depth, step in enumerate(steps):
            here = _step(here, step, SLOT_MODE if depth == 0 else None, create)
            opened.append(here)
        yield here
    finally:
        for fd in opened:
            os.close(fd)


def _private(slot: int, create: bool = True) -> int:
    """The descriptor of <slot>/k2/, K2's own folder inside a slot: made 0700 if missing, entered
    without a symlink, and CHECKED — a folder that was already there with another owner or with
    bits for the group or the others is not K2's alone, and nothing of K2 goes in it."""
    try:
        private = _step(slot, K2_DIR, PRIVATE_MODE, create)
    except (MailboxOutsideRoot, FileNotFoundError):
        raise
    except OSError as e:
        raise PrivateUnavailable(f"{K2_DIR}/ is not a folder K2 can enter ({e.strerror})") from e
    mine = os.fstat(private)
    if mine.st_uid != os.geteuid() or stat.S_IMODE(mine.st_mode) & 0o077:
        os.close(private)
        raise PrivateUnavailable(f"{K2_DIR}/ belongs to uid {mine.st_uid} with mode "
                                 f"{stat.S_IMODE(mine.st_mode):o}: not K2's alone")
    return private


@contextlib.contextmanager
def _allowance_dir(root: str, link: str, create: bool = True):
    """The descriptor of <root>/<link>/k2/allowance/ (made if missing, unless create=False: then a
    folder that is not there is FileNotFoundError)."""
    if create:
        os.makedirs(root, exist_ok=True)
    with _entered(root, link, create=create) as slot:
        private = _private(slot, create)
        try:
            folder = _step(private, ALLOWANCE, PRIVATE_MODE, create)
            try:
                yield folder
            finally:
                os.close(folder)
        finally:
            os.close(private)


def _read_number(folder: int, name: str, key: str) -> int:
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=folder)
    except FileNotFoundError:
        return 0
    with os.fdopen(fd, encoding="utf-8") as f:
        doc = json.load(f)
    value = doc.get(key) if isinstance(doc, dict) else None
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(f"{ALLOWANCE}/{name}: '{key}' is not a number of envelopes")
    return value


def allowance(root: str, link: str, create: bool = True) -> Optional[Tuple[int, int]]:
    """(granted, used) for a link that was ARMED, None for one that never was.
    With create=False it is a pure read: folders that are not there are «never armed», and none is
    made (the operator's `link status` and `stats`).

    THE OPTION (the King, 20/12): with no allowance a link works within the cooldown and the daily
    caps. `link arm` gives it a finite number of envelopes that may reach the Garrison; when they
    are used up the link is not read until the operator arms it again.
    Two writers, never the same file: the operator's CLI writes one `granted-*.json` per arming (two
    armings at once cannot overwrite each other: the allowance is their sum), the Prince writes
    `used.json`. It lives in k2/, survives a restart and does not look at the spending window.
    A file here that cannot be read raises: an allowance that cannot be counted is not unlimited."""
    try:
        with _allowance_dir(root, link, create) as folder:
            grants = sorted(n for n in os.listdir(folder) if n.startswith("granted-") and n.endswith(".json"))
            if not grants:
                return None
            return (sum(_read_number(folder, n, "envelopes") for n in grants),
                    _read_number(folder, "used.json", "used"))
    except FileNotFoundError:
        if create:
            raise
        return None


def _write_whole(folder: int, name: str, doc: dict) -> None:
    """One file of the allowance, published whole or not at all. A write that fails half-way (a
    full disk) leaves NO `.tmp` behind: until 21/12 (round 5) it did, and a leftover whose name
    begins with `granted-` was then counted as an arming by whoever only looked at the beginning."""
    tmp = name + ".tmp"
    try:
        out = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600, dir_fd=folder)
        with os.fdopen(out, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        os.replace(tmp, name, src_dir_fd=folder, dst_dir_fd=folder)
    except BaseException:
        try:
            os.unlink(tmp, dir_fd=folder)
        except OSError:
            pass
        raise


def arm(root: str, link: str, envelopes: int) -> Tuple[int, int]:
    """ADD `envelopes` to the link's allowance (the first arming switches the allowance on). Returns
    (granted, used) as this arming leaves them. Called by the operator's CLI, as K2's own user.

    EITHER IT RAISES AND NOTHING WAS ARMED, OR IT RETURNS AND THE GRANT IS ON DISK (21/12).
    - It READS before it writes: on an allowance that is armed and cannot be read it raises and
      writes nothing. (Round 4, the Lab: the grant was written first, the answer «not done» came
      from the read after it, and every retry added a grant.)
    - It does NOT read again after the grant is published: what it returns is what it read plus
      what it wrote. (Round 5, Freya: a read that failed right after the rename said «not done»
      with the grant on disk — the same defect, one step later.)
    - The folder is listed ONCE, and the first arming removes only what that listing held: with
      two listings, two first armings at once removed each other's grant, and one of two was
      lost (round 5, Freya: 57 times in 200)."""
    if not isinstance(envelopes, int) or isinstance(envelopes, bool) or envelopes < 1:
        raise ValueError(f"an arming adds at least one envelope (received: {shown(envelopes)})")
    with _allowance_dir(root, link) as folder:
        names = sorted(os.listdir(folder))
        grants = [n for n in names if n.startswith("granted-") and n.endswith(".json")]
        granted = used = 0
        if not grants:
            for stale in names:                          # a count left behind by an allowance that was disarmed
                if not stale.startswith("granted-"):     # never another arming's file, even half written
                    try:
                        os.unlink(stale, dir_fd=folder)
                    except FileNotFoundError:
                        pass
        else:
            try:
                granted = sum(_read_number(folder, n, "envelopes") for n in grants)
                used = _read_number(folder, "used.json", "used")
            except (OSError, ValueError) as e:
                raise ValueError(f"the allowance of '{link}' cannot be read ({type(e).__name__}: {e}): NOTHING was "
                                 f"armed. `link disarm {link}` removes it; after that `link arm` sets a new one") from e
        _write_whole(folder, f"granted-{time.time_ns():x}-{uuid.uuid4().hex[:8]}.json",
                     {"envelopes": envelopes, "at": time.time()})
    return granted + envelopes, used


def disarm(root: str, link: str) -> None:
    """Switch the link's allowance off: no count at all, the cooldown and the daily caps only."""
    with _allowance_dir(root, link) as folder:
        for n in os.listdir(folder):
            os.unlink(n, dir_fd=folder)


def _use(root: str, link: str, envelopes: int = 1) -> None:
    """One envelope of an armed link is about to reach the Garrison: counted BEFORE it does."""
    with _allowance_dir(root, link) as folder:
        if any(n.startswith("granted-") for n in os.listdir(folder)):    # disarmed in the meantime: no count
            _write_whole(folder, "used.json", {"used": _read_number(folder, "used.json", "used") + envelopes})


@contextlib.contextmanager
def _inside(root: str, link: str, *names: str, create: bool = False, make: Tuple[str, ...] = ()):
    """K2's own folders inside a slot: yields (private, {name: descriptor}) for <root>/<link>/k2/<name>.
    The same descent as everything else here (_entered, _private: one step at a time, never through
    a symlink, k2/ checked to be K2's alone). With create=False nothing is made: a slot or a k2/
    that is not there is FileNotFoundError, and an inner folder that is not there is None in the
    dict — unless its name is in `make`, the folders the caller is about to WRITE in."""
    opened = []
    try:
        with _entered(root, link, create=create) as slot:
            private = _private(slot, create)
            opened.append(private)
            folders: dict = {}
            for name in names:
                try:
                    folders[name] = _step(private, name, PRIVATE_MODE, create or name in make)
                    opened.append(folders[name])
                except FileNotFoundError:
                    folders[name] = None
            yield private, folders
    finally:
        for fd in opened:
            os.close(fd)


def _card(folder: int, name: str, published: str, reason: str, why: str = "", size: Optional[int] = None) -> None:
    """One CARD in k2/refused/: what K2 writes about a take it refused or found interrupted. The
    published name, the reason, the bytes it saw, the hour — never the bytes themselves. Until
    20/12 the refused FILE was moved here: it was the sender's inode, a sender that kept it open
    could make it grow inside K2's own folder, and removing the name did not give the space back
    (review of the 3c design). Written whole (a .tmp, then renamed), CARD_MAX_BYTES at most."""
    doc = {"file": str(published)[:300], "reason": str(reason)[:64], "why": str(why)[:300],
           "bytes_seen": size, "at": time.time()}
    data = json.dumps(doc).encode("utf-8")
    if len(data) > CARD_MAX_BYTES:                       # cannot happen with the cuts above: a belt
        data = json.dumps({"reason": doc["reason"], "at": doc["at"]}).encode("utf-8")
    tmp = name + ".tmp"
    out = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
    try:
        with os.fdopen(out, "wb") as f:
            f.write(data)
        os.replace(tmp, name, src_dir_fd=folder, dst_dir_fd=folder)
    except BaseException:
        try:
            os.unlink(tmp, dir_fd=folder)
        except OSError:
            pass
        raise


def _remove_taken(taken: int, held: str) -> str:
    """Take `held` out of k2/taken/. Returns '' when it is gone, or why it is not."""
    try:
        os.unlink(held, dir_fd=taken)
        return ""
    except FileNotFoundError:
        return ""
    except OSError as e:
        try:                                             # a folder swapped in between the look and the take
            os.rmdir(held, dir_fd=taken)
            return ""
        except OSError:
            return e.strerror or type(e).__name__


def _read_slot(root: str, link: str, own_uid: Optional[int] = None,
               limit: int = MAX_ENVELOPES_PER_ROUND) -> Tuple[list, list]:
    """Take in charge and read the envelopes the link published in <root>/<link>/to_k2/.
    Returns (envelopes, refusals): an envelope is {"kind", "payload", "_file", "_held", "_receipt",
    "_link"}; a refusal is {"file", "reason", "why", "kept", "taken"} — `taken` says whether the file
    left to_k2/ (it will not come back), `kept` is the name of its card in k2/refused/, if one was
    written. Raises MailboxOutsideRoot when a step of the slot is a symlink. THE CALLER SETTLES each
    envelope when it is done with it (_settle), and calls _recover_slot() BEFORE a round of takes.

    THE FOLDER IS WRITTEN BY A PROGRAM OUTSIDE THE KINGDOMS. What K2 reads here becomes the input of
    a circle, and a circle sends orders back to that program: reading is as dangerous as writing.
    A symlink `x.json` to a file of K2 would hand that file to a model. So nothing is read where
    the link can still touch it:

      0. LOOK BEFORE TAKING. What is not a regular file in to_k2/ (a folder, a FIFO, a symlink) is
         not taken, not opened and not counted: it is left and said. A folder cannot always be taken
         anyway (moving it needs the right to write INSIDE it), and one that cannot would come back
         at every round and use up the round (Valkyrie's review of the v2 design, C2).
      1. TAKE IN CHARGE. Each candidate is renamed, atomically and by descriptors, from to_k2/ into
         <slot>/k2/taken/ under a name K2 makes up. k2/ is K2's alone (0700, checked: a folder that
         was already there with another owner or other bits is not trusted): from this moment the
         link cannot swap that name. Until 20/12 the file was read first and archived BY NAME
         afterwards, in a folder the link could write: the name could be swapped in between, and the
         archive held a file that was not the one that had opened the circle (Freya's review of
         the 3b design, B).
      2. LOOK, where nobody can swap it: it must be a regular file (a symlink is not followed, a
         FIFO is never opened: open() on a FIFO with no writer does not return, and the Dragon's
         round would stop there). Then it is opened O_NOFOLLOW and O_NONBLOCK and looked at again
         through its descriptor: one name only (a belt: a hard link to a file K2 rewrites by rename
         has one name again afterwards), not K2's own file when the users are distinct (`own_uid`),
         and at most MAX_ENVELOPE_BYTES, counted on the bytes READ.
      3. THE RECEIPT. The bytes that were read and found valid are written by K2 in a file of its
         own, k2/received/<name>.json. The link may still hold an open descriptor on what it
         published; it holds none on the receipt. The payload is parsed from those bytes. No
         receipt, no envelope: a circle never opens on something K2 cannot show afterwards.
      4. THE FILE TAKEN IN CHARGE STAYS in k2/taken/ until the caller has finished with the envelope
         (the Garrison has the signal, or the Tower has the refusal) and calls _settle(). So a
         process that dies at ANY point before that leaves a trace: after the take, after the
         receipt, after the signal (same review, C1).

    ONE TAKE WRITES ONE FILE OF K2: a receipt, or — when the take is refused before the receipt — a
    CARD in k2/refused/ (_card), and then the sender's file is removed from k2/taken/ at once. The
    refused bytes are not kept: the reason is on the card and in the Tower. IF THE CARD CANNOT BE
    WRITTEN the file goes all the same, and the refusal is in the Tower and in the log only, with
    «no card written»: kept in k2/taken/ it would be a file per refusal outside every count. A file that is not
    `*.json` (a writer's .tmp) is not ours to judge and is left where it is, without a word.

    Per round: at most MAX_SCANNED_PER_ROUND entries of to_k2/ are looked at and at most `limit` are
    taken; the rest waits for the next round."""
    envelopes: list = []
    refusals: list = []
    stamp = f"{time.time_ns():x}"

    def made_up(name: str) -> str:
        """A name of K2's own for what it takes: unique, short enough for any file system, and still
        readable (the tail is the published name, cleaned)."""
        tail = re.sub(r"[^A-Za-z0-9._-]", "_", name)[-80:]
        return f"{stamp}-{uuid.uuid4().hex[:8]}-{tail}"

    def refuse(name, reason, why="", kept="", taken=False, left=False):
        # `left`: the file of the take is STILL in k2/taken/ (it was refused and could not be removed)
        refusals.append({"file": _published(name), "reason": reason, "why": why, "kept": kept, "taken": taken,
                         "left": left})

    opened = []
    try:
        with _entered(root, link) as slot:
            box = _step(slot, TO_K2)
            opened.append(box)
            try:
                private = _private(slot)
                opened.append(private)
                for inner in (TAKEN, RECEIVED, REFUSED):
                    opened.append(_step(private, inner, PRIVATE_MODE))
                taken, received, refused_dir = opened[-3:]
            except MailboxOutsideRoot:
                raise
            except OSError as e:
                refuse(K2_DIR, "private_unavailable", f"{link}/{K2_DIR}: {e}: nothing is taken in charge")
                return envelopes, refusals

            def set_aside(held, name, reason, why="", size=None):
                """Refused after the take and before the receipt: a card, and the file goes."""
                card, notes = held + ".bad.json", []
                try:
                    _card(refused_dir, card, name, reason, why, size)
                except OSError as e:
                    card = ""
                    notes.append(f"no card written: {e.strerror}")
                left = _remove_taken(taken, held)
                if left:
                    notes.append(f"not removed from {TAKEN}/: {left}")
                refuse(name, reason, "; ".join([why] * bool(why) + notes), card, taken=True, left=bool(left))

            names, scanned, stopped_at_limit = [], 0, False
            with os.scandir(box) as entries:
                for entry in entries:
                    scanned += 1
                    if entry.name.endswith(".json"):
                        names.append(entry.name)
                    if scanned >= MAX_SCANNED_PER_ROUND:
                        stopped_at_limit = True
                        break
            took = 0
            for name in sorted(names):
                if took >= max(0, limit):
                    break
                try:
                    there = os.stat(name, dir_fd=box, follow_symlinks=False)
                except OSError:
                    continue                                 # gone in the meantime: nothing to say
                if not stat.S_ISREG(there.st_mode):
                    refuse(name, "not_a_regular_file", "a symlink, a FIFO, a folder: left where it is, not taken")
                    continue
                held = made_up(name)
                try:
                    os.rename(name, held, src_dir_fd=box, dst_dir_fd=taken)
                except FileNotFoundError:
                    continue
                except OSError as e:
                    refuse(name, "not_taken", f"left where it is: {e.strerror}")
                    continue
                took += 1
                if not _ENVELOPE_NAME.fullmatch(name):
                    set_aside(held, name, "bad_name", "an envelope's name is letters, digits, . _ - and .json")
                    continue
                if not stat.S_ISREG(os.stat(held, dir_fd=taken, follow_symlinks=False).st_mode):
                    set_aside(held, name, "not_a_regular_file", "a symlink, a FIFO, a folder: not opened")
                    continue
                try:
                    fd = os.open(held, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=taken)
                except OSError as e:
                    set_aside(held, name, "not_readable", e.strerror)
                    continue
                size = None
                try:
                    info = os.fstat(fd)
                    size = info.st_size
                    if not stat.S_ISREG(info.st_mode):
                        set_aside(held, name, "not_a_regular_file", "not a file once opened")
                        continue
                    if info.st_nlink != 1:
                        set_aside(held, name, "hard_linked", f"the file has {info.st_nlink} names", size)
                        continue
                    if own_uid is not None and info.st_uid == own_uid:
                        set_aside(held, name, "owned_by_k2", "the file belongs to K2's own user", size)
                        continue
                    data = b""
                    while len(data) <= MAX_ENVELOPE_BYTES:
                        piece = os.read(fd, MAX_ENVELOPE_BYTES + 1 - len(data))
                        if not piece:
                            break
                        data += piece
                except OSError as e:
                    set_aside(held, name, "not_readable", e.strerror, size)
                    continue
                finally:
                    os.close(fd)
                if len(data) > MAX_ENVELOPE_BYTES:
                    set_aside(held, name, "too_big", f"more than {MAX_ENVELOPE_BYTES} bytes", len(data))
                    continue
                try:
                    doc = json.loads(data.decode("utf-8"))
                except (ValueError, RecursionError) as e:    # UnicodeDecodeError is a ValueError
                    set_aside(held, name, "not_json", type(e).__name__, len(data))
                    continue
                kind = doc.get("kind") if isinstance(doc, dict) else None
                payload = doc.get("payload") if isinstance(doc, dict) else None
                if not isinstance(kind, str) or not _KIND.fullmatch(kind) or not isinstance(payload, dict):
                    set_aside(held, name, "not_an_envelope", 'an envelope is {"kind": <name>, "payload": {...}}',
                              len(data))
                    continue
                receipt = held if held.endswith(".json") else held + ".json"
                try:
                    out = os.open(receipt + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                  0o600, dir_fd=received)
                    try:
                        with os.fdopen(out, "wb") as f:
                            f.write(data)
                        os.replace(receipt + ".tmp", receipt, src_dir_fd=received, dst_dir_fd=received)
                    except BaseException:
                        try:
                            os.unlink(receipt + ".tmp", dir_fd=received)
                        except OSError:
                            pass
                        raise
                except OSError as e:
                    set_aside(held, name, "receipt_failed", f"no receipt ({e.strerror}): no envelope either",
                              len(data))
                    continue
                envelopes.append({"kind": kind, "payload": payload, "_file": name, "_held": held,
                                  "_receipt": receipt, "_link": link})
            if stopped_at_limit and not took:
                # Entries that never leave to_k2/ keep the first places at every round, and an envelope
                # behind them is never seen: a thousand .tmp of a sender that died, or a thousand FIFOs
                # named *.json (each refused once, then silent). It is the link's own harm, but it must
                # not be silent: the scan stopped at its limit and NOTHING was taken in charge.
                refuse(TO_K2, "scan_limit_reached",
                       f"{MAX_SCANNED_PER_ROUND} entries looked at and nothing among them could be taken: what "
                       f"is behind them is not seen until they are removed")
    finally:
        for fd in opened:
            os.close(fd)
    return envelopes, refusals


def _recover_slot(root: str, link: str, sweep: bool = False) -> list:
    """What a round that did not finish left in the slot. Returns refusals, in the shape of
    _read_slot's. It reads nothing of the link, signals nothing, and makes no folder in a slot that
    has none: it is called at every round for every ACTIVE link, whatever its route, its queue and
    its disk say.

    FIRST the `*.tmp` left in k2/received/ and k2/refused/ (a receipt or a card that a process
    which died was writing): removed. THEN k2/taken/: for each file a round left there, ONE card
    `<take>.interrupted.json` in k2/refused/ — if the take has a card already, no other is written —
    and then the file is removed. It is NOT read again: the same circle would open, and be paid,
    twice. The receipt of that take, if there is one, stays where it is. In this order, so that the
    card is not added to the .tmp of the same take.
    The .tmp are looked for only when there is something in k2/taken/ or when `sweep` is asked (the
    first round of a Prince): only a process that died leaves one, and k2/refused/ can hold
    thousands of cards — listing it at every round of the Dragon would be a cost for nothing."""
    refusals: list = []
    try:
        with _inside(root, link, TAKEN, RECEIVED, REFUSED) as (private, folders):
            taken = folders[TAKEN]
            left = sorted(os.listdir(taken)) if taken is not None else []
            if not left and not sweep:
                return refusals
            for name in (RECEIVED, REFUSED):
                if folders[name] is None:
                    continue
                for entry in os.listdir(folders[name]):
                    if entry.endswith(".tmp"):
                        try:
                            os.unlink(entry, dir_fd=folders[name])
                        except OSError as e:
                            # Said (once, by the Prince) and LOOKED FOR AGAIN at the next round:
                            # until 21/12 it was a line in the log, the slot counted as swept,
                            # and the leftover stayed until the next start.
                            refusals.append({"file": f"{name}/{entry}", "reason": "leftover_not_removed",
                                             "kept": "", "taken": False, "left": False,
                                             "why": f"a leftover '{entry}' in {K2_DIR}/{name}/ could not be "
                                                    f"removed ({e.strerror}): looked for again at every round"})
            if not left:
                return refusals
            cards = folders[REFUSED]
            made_here = cards is None
            if made_here:
                cards = _step(private, REFUSED, PRIVATE_MODE)
            try:
                for held in left:
                    card, written, why = held + ".interrupted.json", False, ""
                    has_card = any(_exists(cards, held + tail) for tail in (".bad.json", ".interrupted.json"))
                    if not has_card:
                        try:
                            _card(cards, card, held, "interrupted",
                                  "taken in charge by a round that did not finish")
                            written = True
                        except OSError as e:
                            why = f"no card written ({e.strerror}): left in {TAKEN}/ for the next round"
                    if has_card or written:
                        left_why = _remove_taken(taken, held)
                        if left_why:
                            why = (f"not removed from {TAKEN}/: {left_why}: nothing more of this link is "
                                   f"taken in charge until it is")
                    # `left`: the take is STILL in k2/taken/ after this recovery (no card could be
                    # written, or the file could not be removed). The Prince takes nothing more
                    # from this link while one is: ONE take at a time, also when it cannot go.
                    if written:
                        refusals.append({"file": held, "reason": "interrupted", "kept": card, "taken": True,
                                         "left": bool(why),
                                         "why": ("taken in charge by a round that did not finish: it may or may "
                                                 "not have reached the queue" + (f"; {why}" if why else ""))})
                    elif why:
                        refusals.append({"file": held, "reason": "take_not_closed", "kept": "", "taken": False,
                                         "left": True, "why": why})
            finally:
                if made_here:
                    os.close(cards)
    except FileNotFoundError:
        pass                                             # no slot, or no k2/ in it: nothing was ever taken
    return refusals


def _exists(folder: int, name: str) -> bool:
    try:
        os.stat(name, dir_fd=folder, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False


def _read_receipt(root: str, link: str, receipt: str) -> dict:
    """The payload of an envelope, read back from its receipt. The Garrison is given the NAME of the
    receipt, not the text: its state is rewritten whole at every signal, and with the texts in it a
    link that publishes big envelopes made it write gigabytes and stopped the Dragon's round for
    seconds (review of the 3b code, C2).

    LOOKED FOR IN k2/received/ AND THEN IN k2/done/. It is the net under every release: a receipt
    that was released and that a queue names again (a state of the Garrison put back, a second
    Dragon) is still read, until it is pruned. Nothing is made: a folder that is not there holds no
    receipt. FileNotFoundError when it is in neither.

    ONE FOLDER AT A TIME (21/12, review of the 3c code, N1): each is entered only when it is its
    turn. Until then both were opened before anything was read, and a done/ that could not be
    entered hid a receipt that was right there in received/: the circle did not open, and the next
    start released the receipt nobody had read. Now a folder that cannot be entered does not hide
    what the other holds; if the receipt is found in neither, the first error met is raised.

    «CANNOT BE ENTERED» IS ALSO A FOLDER THAT IS A SYMLINK (21/12, found by the Lab's review):
    _inside() refuses it with MailboxOutsideRoot, which is not an OSError — it left the loop, done/
    was never looked at, and a report that was there was left out of its circle."""
    if not _ENVELOPE_NAME.fullmatch(receipt or ""):
        raise ValueError(f"not a receipt's name: {receipt!r}")
    data, first_error = None, None
    for name in (RECEIVED, DONE):
        try:
            with _inside(root, link, name) as (_, folders):
                if folders[name] is None:
                    continue
                fd = os.open(receipt, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=folders[name])
                with os.fdopen(fd, "rb") as f:
                    data = f.read(MAX_ENVELOPE_BYTES + 1)
        except FileNotFoundError:
            continue
        except (OSError, MailboxOutsideRoot) as e:
            first_error = first_error or e
            continue
        break
    if data is None:
        if first_error is not None:
            raise first_error
        raise FileNotFoundError(f"receipt {receipt!r} is neither in {RECEIVED}/ nor in {DONE}/")
    doc = json.loads(data.decode("utf-8"))
    payload = doc.get("payload") if isinstance(doc, dict) else None
    if not isinstance(payload, dict):
        raise ValueError(f"receipt {receipt!r} does not hold an envelope")
    return payload


def _release(root: str, link: str, receipts) -> Tuple[list, list]:
    """K2 HAS FINISHED with these receipts: each one goes from k2/received/ to k2/done/.
    Returns (released, [(name, why it was not)]). Never raises.

    For each: its time is set to now (utime), THEN it is renamed — by descriptors, in this order.
    The age of a released receipt is the time of its release: the days it is kept start when K2 has
    finished with it, not when it arrived (an envelope can wait for months behind a route). If one
    of the two fails the receipt stays live, and it is said. One that is already in done/ is fine.
    done/ means «K2 has finished with it», NOT «a circle read it»: the queue of the sessions is in
    memory, and a stop after the queueing loses the session."""
    released: list = []
    failed: list = []
    names = [n for n in receipts if isinstance(n, str) and _ENVELOPE_NAME.fullmatch(n)]
    failed.extend((n, "not a receipt's name") for n in receipts if n not in names)
    if not names:
        return released, failed
    try:
        with _inside(root, link, RECEIVED, DONE, make=(DONE,)) as (_, folders):
            received, done = folders[RECEIVED], folders[DONE]
            for name in names:
                try:
                    if received is None:
                        raise FileNotFoundError(name)
                    os.utime(name, dir_fd=received, follow_symlinks=False)
                    os.rename(name, name, src_dir_fd=received, dst_dir_fd=done)
                    released.append(name)
                except FileNotFoundError:
                    if _exists(done, name):
                        released.append(name)            # released already: fine as it is
                    else:
                        failed.append((name, f"neither in {RECEIVED}/ nor in {DONE}/"))
                except OSError as e:
                    failed.append((name, e.strerror or type(e).__name__))
    except (OSError, MailboxOutsideRoot) as e:
        done_already = set(released)
        failed.extend((n, f"{type(e).__name__}: {e}") for n in names if n not in done_already)
    for name, why in failed:
        logger.warning(f"[PRINCE] receipt '{name}' of link '{link}' not released ({why}): it stays live")
    return released, failed


def _live_receipts(root: str, link: str) -> list:
    """The names of the receipts in k2/received/ now. A PURE READ: nothing is made. Raises what
    the descent raises; a slot or a folder that is not there holds none."""
    try:
        with _inside(root, link, RECEIVED) as (_, folders):
            if folders[RECEIVED] is None:
                return []
            return sorted(n for n in os.listdir(folders[RECEIVED]) if _ENVELOPE_NAME.fullmatch(n))
    except FileNotFoundError:
        return []


def _count(folder: Optional[int]) -> dict:
    """{"files", "bytes"} of the REGULAR files of a folder, whatever their name: the sum of their
    sizes and how many. A folder that is not there holds nothing. An entry that cannot be looked at
    RAISES: «it could not be measured» must never read as «zero». An entry that was REMOVED while
    the folder was being counted (`link clear`, the Librarian) is not there: it is not counted,
    and the count goes on — raised, it read as «the slot is not there», all zeros (21/12, D3)."""
    files = size = 0
    if folder is not None:
        with os.scandir(folder) as entries:
            for entry in entries:
                try:
                    info = entry.stat(follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if stat.S_ISREG(info.st_mode):
                    files += 1
                    size += info.st_size
    return {"files": files, "bytes": size}


def _census(root: str, link: str) -> dict:
    """What K2 wrote in a slot: {"received": {"files", "bytes"}, "done": {...}, "refused": {...}}.
    A PURE READ: nothing is made (a slot that is not there is all zeros). Raises if it cannot be
    measured — also when something vanishes UNDER the count, once the slot was entered: all zeros
    would read as «an empty slot», and the takes would go on (21/12, the twin of slot_stats)."""
    entered = False
    try:
        with _inside(root, link, RECEIVED, DONE, REFUSED) as (_, folders):
            entered = True
            return {name: _count(folders[name]) for name in (RECEIVED, DONE, REFUSED)}
    except FileNotFoundError:
        if entered:
            raise
        return {name: {"files": 0, "bytes": 0} for name in (RECEIVED, DONE, REFUSED)}


def _budget(census: dict) -> int:
    """How many envelopes may still be taken in charge in a slot that holds `census`: each take
    writes ONE file of K2, a receipt of MAX_ENVELOPE_BYTES at most or a card. Never below zero: a
    slot that is already over gives no takes, not a negative number.

    IT IS A THRESHOLD, NOT A MAXIMUM TO THE BYTE. What can take a slot past it, and by how much:
      - the cards of the recovery: one per take that was interrupted or not closed, CARD_MAX_BYTES each;
      - a .tmp a stop left behind, until the recovery removes it: MAX_ENVELOPE_BYTES at most;
      - a second Dragon on the same slot (a declared limit: the Garrison's contract excludes it).
    In one Dragon, with no stops, the takes do not take a slot past the threshold.
    NOT measured: the blocks allocated, the free space of the volume, to_k2/ (the system's quotas
    are for that), k2/taken/ (one file at a time, the sender's), k2/allowance/, the Tower, the sum
    of several slots."""
    used = sum(census[name]["bytes"] for name in (RECEIVED, DONE, REFUSED))
    files = sum(census[name]["files"] for name in (RECEIVED, DONE, REFUSED))
    return max(0, min((SLOT_MAX_BYTES - used) // MAX_ENVELOPE_BYTES, SLOT_MAX_FILES - files))


def _waiting(root: str, link: str) -> bool:
    """Is there a candidate in to_k2/ (a name that ends with .json, among the first
    MAX_SCANNED_PER_ROUND entries)? The reader's own descent: the slot and to_k2/ are MADE here if
    missing, as the reader makes them — the first step of a slot must be K2's (SLOT_MODE)."""
    os.makedirs(root, exist_ok=True)
    with _entered(root, link) as slot:
        box = _step(slot, TO_K2)
        try:
            with os.scandir(box) as entries:
                for scanned, entry in enumerate(entries, 1):
                    if entry.name.endswith(".json"):
                        return True
                    if scanned >= MAX_SCANNED_PER_ROUND:
                        return True                      # the reader has a word to say about this (scan_limit_reached)
        finally:
            os.close(box)
    return False


def slot_stats(root: str, link: str) -> dict:
    """What a link's slot holds now. A PURE READ: nothing is made, nothing is moved.
    {"created": False} for a slot that is not there yet; else how many envelopes wait in to_k2/
    (at most MAX_SCANNED_PER_ROUND entries are looked at: `waiting_capped` says if it stopped
    there); for each of K2's own folders how many regular files and how many bytes (taken/, the
    LIVE receipts of received/, the RELEASED ones of done/, the cards of refused/); how far the
    slot is from its two thresholds (`left`), or how much it is over them (`over`); and how many
    envelopes the Prince would still take in charge (`takes`: _budget, zero before `left` is).
    Raises if a folder cannot be measured: a number that is not there is not a zero."""
    out: dict = {"created": False}
    try:
        with _entered(root, link, create=False) as slot:
            out["created"] = True
            waiting = scanned = 0
            try:
                box = _step(slot, TO_K2, create=False)
            except FileNotFoundError:
                box = None
            if box is not None:
                try:
                    with os.scandir(box) as entries:
                        for entry in entries:
                            scanned += 1
                            waiting += entry.name.endswith(".json")
                            if scanned >= MAX_SCANNED_PER_ROUND:
                                break
                finally:
                    os.close(box)
            out["waiting"], out["waiting_capped"] = waiting, scanned >= MAX_SCANNED_PER_ROUND
            try:
                private = _private(slot, create=False)
            except FileNotFoundError:
                return out
            try:
                for name in (TAKEN, RECEIVED, DONE, REFUSED):
                    try:
                        folder = _step(private, name, create=False)
                    except FileNotFoundError:
                        out[name] = {"files": 0, "bytes": 0}
                        continue
                    try:
                        out[name] = _count(folder)
                    finally:
                        os.close(folder)
            finally:
                os.close(private)
            used = sum(out[name]["bytes"] for name in (RECEIVED, DONE, REFUSED))
            files = sum(out[name]["files"] for name in (RECEIVED, DONE, REFUSED))
            out["left"] = {"bytes": max(0, SLOT_MAX_BYTES - used), "files": max(0, SLOT_MAX_FILES - files)}
            # How many envelopes the Prince would still take in charge, by ITS rule (_budget): zero
            # already when less than one envelope of bytes is left, which `left` alone does not say
            # (round 6, the Lab's review: `stats` showed room while nothing was taken).
            out["takes"] = _budget(out)
            out["over"] = {"bytes": max(0, used - SLOT_MAX_BYTES), "files": max(0, files - SLOT_MAX_FILES)}
    except FileNotFoundError:
        # «The slot is not there» is the ONLY thing this may mean. Once the slot was entered,
        # something that vanished under the count is «not measured»: until 21/12 it came out as
        # a dict cut short (no done, no refused, no thresholds) that read as a good answer.
        if out["created"]:
            raise
    return out


def prune_slot(root: str, link: str, before_ns: Optional[int]) -> dict:
    """Remove from <slot>/k2/done/ and <slot>/k2/refused/ the regular files OLDER than `before_ns`
    (None: all of them). Returns {"done", "refused"}: how many were removed from each.

    THE AGE IS THE TIME OF THE FILE (st_mtime), read without following a symlink. Only K2 writes in
    those folders: for a released receipt it is the time of the release, for a card the time of the
    refusal — the days start when K2 has finished with it. THE CLOCK: jumped ahead when the file
    was made, or back when it is pruned, it makes the file last longer; jumped ahead when it is
    pruned, it shortens the life of what is already released. Never of a live receipt:
    k2/received/ IS NOT TOUCHED HERE, AT ANY AGE, and there is no command that touches it.

    NOT TOUCHED either: k2/taken/ (the reader's), k2/allowance/ (live data of government), to_k2/
    and king_to_kingdom/ (the linked program's own). SKIPPED: the `*.tmp` (only the recovery
    removes them) and the files of a take that is still in k2/taken/ — a pruning between the
    release and the settling would make a finished take read as «interrupted». THE TAKE IS LOOKED
    FOR AFTER THE FILE WAS LISTED, right before it goes (21/12, N3): a file of a take is written
    while the take is in k2/taken/ and the take leaves after it, so a take that is not there at
    that moment is closed, and a closed take does not open again. Until then k2/taken/ was listed
    once, before the two folders: the card of a take that came in between was removed.
    The same descent as the reader, and nothing is made: if k2/ is not K2's alone, or is not
    there, nothing is removed. It knows nothing of the Garrison. Raises what the descent raises
    (MailboxOutsideRoot, PrivateUnavailable); a slot that is not there is all zeros."""
    out = {DONE: 0, REFUSED: 0}
    try:
        with _inside(root, link, TAKEN, DONE, REFUSED) as (_, folders):
            taken = folders[TAKEN]
            for name in (DONE, REFUSED):
                folder = folders[name]
                if folder is None:
                    continue
                for entry in sorted(os.listdir(folder)):
                    if entry.endswith(".tmp"):
                        continue
                    try:
                        info = os.stat(entry, dir_fd=folder, follow_symlinks=False)
                        if not stat.S_ISREG(info.st_mode):
                            continue
                        if before_ns is not None and info.st_mtime_ns >= before_ns:
                            continue
                        if taken is not None and any(entry == held or entry.startswith(held + ".")
                                                     for held in os.listdir(taken)):
                            continue                         # its take is open NOW: not touched
                        os.unlink(entry, dir_fd=folder)
                        out[name] += 1
                    except FileNotFoundError:
                        pass
    except FileNotFoundError:
        pass
    return out


def _settle(root: str, link: str, held: str) -> bool:
    """The caller is done with an envelope: the file taken in charge leaves k2/taken/. Until this is
    called the file stays there, and the recovery of the next round says «interrupted». Never
    raises: False when the file could not be removed — THE CALLER READS IT, and stops its round
    there (the recovery will try again)."""
    try:
        with _inside(root, link, TAKEN) as (_, folders):
            if folders[TAKEN] is not None:
                os.unlink(held, dir_fd=folders[TAKEN])
        return True
    except FileNotFoundError:
        return True                                      # it is not there: there is nothing to settle
    except (OSError, MailboxOutsideRoot) as e:
        logger.warning(f"[PRINCE] envelope '{held}' of link '{link}' not settled: {e}")
        return False


# A markdown fence around the JSON: ```json ... ``` (or a bare ```).
_FENCE = re.compile(r"^```[A-Za-z0-9_-]*[ \t]*\r?\n(.*?)\r?\n?```$", re.DOTALL)
# A line `name [JSON list]`: the form a manual of commands shows every order in.
_VERB_LINE = re.compile(r"^\s*([a-z][a-z0-9_]*)\s+(\[.*\])\s*$")


def _clean_block(blob: str) -> str:
    """The text of a command block, ready for json.loads.

    Two shapes a model produces that have one reading only:
      - an opening marker INSIDE the block (the Oracle quoted it in its prose before opening the real
        one): the block starts after the LAST opening marker, a marker is never valid content;
      - the JSON inside a ```json ... ``` fence.
    Everything else goes through as it is, and json.loads decides."""
    text = blob or ""
    last, length = -1, 0
    for opening, _ in COMMANDS_MARKER_PAIRS:
        pos = text.rfind(opening)
        if pos > last:
            last, length = pos, len(opening)
    if last >= 0:
        text = text[last + length:]
    text = text.strip()
    fence = _FENCE.match(text)
    if fence:
        text = fence.group(1).strip()
    return text


def _verb_form(text: str) -> Optional[list]:
    """A block written as `name ["arg", ...]`, one command per line. One line of another kind, or a
    list that does not parse, and the whole block is unreadable (None): nothing is guessed by halves."""
    commands = []
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        m = _VERB_LINE.match(line)
        if not m:
            return None
        try:
            args = json.loads(m.group(2))
        except Exception:
            return None
        if not isinstance(args, list):
            return None
        commands.append({"command": m.group(1), "args": args})
    return commands or None


def extract_commands(verdict: str) -> Tuple[list, int]:
    """(the commands found in the verdict, how many blocks were unreadable).

    Every START/END pair is an independent block: a block with broken JSON is counted as unreadable
    and does not lose the valid commands of the other blocks."""
    verdict = verdict or ""
    pattern = "|".join(re.escape(a) + r"(.*?)" + re.escape(b) for a, b in COMMANDS_MARKER_PAIRS)
    blocks = [next((g for g in found if g.strip()), "") if isinstance(found, tuple) else found
              for found in re.findall(pattern, verdict, re.DOTALL)]
    unreadable = 0
    # A block opened and never closed: an opening marker in what is left once the closed blocks are
    # taken out. Looked for in the REST, not only when no block closed at all: an open block after
    # a closed one used to vanish without a word (review of step 3a, D6).
    rest = re.sub(pattern, "", verdict, flags=re.DOTALL)
    if any(a in rest for a, _ in COMMANDS_MARKER_PAIRS):
        unreadable += 1
    commands: list = []
    for blob in blocks:
        blob = _clean_block(blob)
        if not blob:
            continue
        try:
            parsed = json.loads(blob)
        except Exception:
            by_verb = _verb_form(blob)
            if by_verb is None:
                unreadable += 1
            else:
                commands.extend(by_verb)
            continue
        if not isinstance(parsed, list):
            unreadable += 1
            continue
        good = [c for c in parsed if isinstance(c, dict) and "command" in c]
        if len(good) < len(parsed):
            unreadable += 1                              # entries that are not commands: said, not hidden
        commands.extend(good)
    return commands, unreadable


def _fuse_reports(pieces, sender: str, left_out: int = 0) -> str:
    """The text the figures read when N envelopes open ONE circle: the reports in the order they
    arrived, each under a line that says which one it is and who left it. One report goes through
    under the same line: the same event must not read differently on two roads. The words are
    written for a model: the Garrison's own reason for the opening stays out of it. `left_out` is
    how many reports arrived and are not in `pieces` (one circle reads MAX_FUSED_BYTES at most):
    the text says so, because a reader that is not told takes what it sees for everything."""
    texts = [p.strip() for p in pieces if isinstance(p, str) and p.strip()]
    if not texts:
        return ""
    total = len(texts)
    out = [f"── report {i} of {total} — left by '{sender}' ──\n{t}" for i, t in enumerate(texts, 1)]
    head = ""
    if total > 1 or left_out:
        head = f"[{total} report{'s' if total != 1 else ''} from '{sender}', in the order they arrived"
        head += (f"; {left_out} more arrived and are not shown here: together they are more than one "
                 f"circle reads]\n\n" if left_out else "]\n\n")
    return head + "\n\n".join(out)


class Prince:
    def __init__(self, monk: Optional[Any] = None, tower: Optional[Any] = None,
                 garrison: Optional[Any] = None, session_queue: Optional[Any] = None):
        # The Monk is read for the box: its targets at delivery, and whether it is registered when
        # an envelope would open a circle in it. None is supported and closes both (fail-closed).
        self.monk = monk
        self.tower = tower
        # The inbound half needs both: the Garrison decides when a circle opens, the queue is where
        # the Dragon takes its sessions. Without one of them nothing is read: an envelope that is
        # read is archived, and it must not be archived for nothing.
        self.garrison = garrison
        self.session_queue = session_queue
        self._dropped_seen: dict = {}
        self._dropped_seeded = False
        self._said: set = set()                          # what was already said once by this Prince: conditions
        self._said_names: set = set()                    # ... and file names (forgotten at SAID_NAMES_MAX)
        self._notes: dict = {}                           # session id -> what its opening left out or could not read
        self._recovered: set = set()                     # the links whose slot this Prince has swept once
        self._start_notes: list = []                     # what release_at_start() found: for the Tower, at round one
        self._full_pruned_at: dict = {}                  # link -> when its full slot was last pruned by age
        # THE DAYS OF THE SLOTS ARE THE LIBRARIAN'S (`links_keep_days`): the Dragon gives them here
        # when it builds the Librarian, and prune_links() keeps them at every pass (21/12, N4).
        # KEEP_DAYS is what holds with no Librarian. A full slot is pruned with THIS number: until
        # then it was always KEEP_DAYS, and a Librarian told to keep 60 days kept 30 there.
        # It is a property: whatever is assigned goes through days_or_none() (see keep_days).
        self._keep_days = KEEP_DAYS
        self._takes_left: set = set()                    # the links with a take the recovery could not remove

    # ── OUTBOUND: a circle -> a linked program ────────────────────────────────────────────────────

    async def relay_outbound(self, session, session_id: Optional[str] = None) -> int:
        """Deliver the commands of a finished pro circle to its link. Returns how many orders were
        written. Never raises.

        `session_id` is the id the order carries, and it must be one K2 can look up afterwards: the
        Dragon passes the id the session is recorded under (the Monk's row, the transcript). Without
        it the session's own id is used — which is the right one for a Super Circle, whose two phases
        are saved under their own ids."""
        try:
            return await self._relay_outbound(session, session_id)
        except Exception as e:                           # a bug here must not fail a finished circle
            logger.error(f"[PRINCE] relay_outbound failed: {type(e).__name__}: {e}")
            await self._refuse("?", str(session_id or getattr(session, "session_id", "") or ""), "xx",
                               "internal_error", {"error": f"{type(e).__name__}: {e}"})
            return 0

    async def _relay_outbound(self, session, recorded_id: Optional[str] = None) -> int:
        verdict = getattr(session, "oracle_verdict", "") or ""
        if not verdict:
            return 0
        # A Super Circle returns two phases: the one that closes is phase 2.
        base = session.phase2 if hasattr(session, "phase2") else session
        session_id = str(recorded_id or getattr(base, "session_id", "") or "")
        commands, unreadable = extract_commands(verdict)
        if not commands and not unreadable:
            return 0                                     # nothing to deliver, nothing to say

        pro_key = getattr(base, "pro_key", "") or ""
        target = getattr(base, "pro_target", "") or ""
        box = getattr(base, "circle_context", "default")
        allowed = getattr(base, "pro_commands", None)

        if unreadable:
            logger.warning(f"[PRINCE] {unreadable} command block(s) unreadable in the verdict of "
                           f"session {session_id[:8]} — dropped")
            await self._refuse(target or "?", session_id, "bk", "unreadable_block",
                               {"blocks": unreadable, "pro_key": pro_key})
        if not commands:
            return 0

        # Gate 1 — the stamp.
        if not pro_key or not target:
            logger.warning(f"[PRINCE] session {session_id[:8]} carries no delivery stamp "
                           f"(pro_key={pro_key!r}, pro_target={target!r}) — "
                           f"{len(commands)} command(s) dropped")
            await self._refuse(target or "?", session_id, "st", "no_stamp",
                               {"pro_key": pro_key, "pro_target": target,
                                "commands_dropped": len(commands)})
            return 0

        # Gate 2 — the link. A kingdom is never one: no mailbox is resolved for this target.
        if not circle_links.is_active(target):
            why = circle_links.why_off(target) or "not a link declared in CIRCLE_LINKS"
            logger.warning(f"[PRINCE] target '{target}' of circle '{pro_key}' is not an active link "
                           f"({why}) — {len(commands)} command(s) dropped, no mailbox resolved")
            await self._refuse(target, session_id, "ln", "target_not_linked",
                               {"pro_key": pro_key, "why": why, "commands_dropped": len(commands)})
            return 0

        # Gate 3 — the box, as it is NOW.
        if not await self._target_allowed(box, target):
            logger.warning(f"[PRINCE] box '{box}' does not have '{target}' among its targets — "
                           f"{len(commands)} command(s) dropped")
            await self._refuse(target, session_id, "bx", "target_not_allowed",
                               {"circle_context": box, "commands_dropped": len(commands)})
            return 0

        # Gate 4 — command by command. One refusal does not stop the ones after it.
        delivered = 0
        for seq, raw in enumerate(commands):
            try:
                delivered += await self._dispatch_one(raw, target, session_id, seq, allowed, pro_key)
            except Exception as e:                       # a bug on ONE command is that command's refusal
                logger.error(f"[PRINCE] command {seq:02d} failed: {type(e).__name__}: {e}")
                await self._refuse(target, session_id, f"{seq:02d}", "internal_error",
                                   {"raw": raw, "error": f"{type(e).__name__}: {e}"})
        return delivered

    async def _target_allowed(self, box: str, target: str) -> bool:
        """True only if the Monk confirms this box has `target` among its targets. Every other case
        (no Monk, lookup failed, box not registered) denies."""
        if self.monk is None:
            logger.warning("[PRINCE] no Monk — targets cannot be verified, denied (fail-closed)")
            return False
        try:
            reunion = await self.monk.get_reunion(box)
        except Exception as e:
            logger.warning(f"[PRINCE] target check failed for box '{box}': {e} — denied (fail-closed)")
            return False
        if not reunion:
            return False
        if reunion.get("reunion_id") != box:
            # The registry fell back on another box: targets are not inherited.
            logger.warning(f"[PRINCE] box '{box}' is not registered (the registry fell back on "
                           f"'{reunion.get('reunion_id')}') — denied")
            return False
        from circle_monk import CircleMonk
        return CircleMonk.box_may_target(reunion, target)

    async def _dispatch_one(self, raw: dict, target: str, session_id: str, seq: int,
                            allowed, pro_key: str) -> int:
        name = raw.get("command", "")
        args = raw.get("args", [])
        tag = f"{seq:02d}"
        if not isinstance(name, str):
            # Before the whitelist: lawyer.permesso looks the name up in a set, and a list there is
            # a TypeError that used to drop the whole block as internal_error (review, D5).
            return await self._refuse(target, session_id, tag, "command_name_not_a_string", {"raw": raw})
        if not isinstance(args, (list, tuple)):
            return await self._refuse(target, session_id, tag, "args_not_a_list", {"raw": raw})
        args = list(args)

        kingdom = circle_links.get(target)
        if kingdom is None:
            return await self._refuse(target, session_id, tag, "manifest_unavailable", {"raw": raw})

        import lawyer
        if not lawyer.permesso(name, allowed):
            return await self._refuse(target, session_id, tag, "command_not_allowed_for_circle",
                                      {"raw": raw, "pro_key": pro_key, "allowed": sorted(allowed or ())})

        cmd = kingdom.by_name(name)
        if cmd is None:
            return await self._refuse(target, session_id, tag, "unknown_command", {"raw": raw})
        if getattr(cmd, "build", None) is None:
            return await self._refuse(target, session_id, tag, "local_command_not_dispatchable",
                                      {"raw": raw})
        try:
            order = cmd.build(args, trust_paths=False)
        except CommandError as e:
            return await self._refuse(target, session_id, tag, "build_command_error",
                                      {"raw": raw, "error": str(e)})
        if order is None:
            return await self._refuse(target, session_id, tag, "empty_build", {"raw": raw})

        order["source"] = "prince"
        order["origin"] = "prince"
        order["session_id"] = session_id

        # Only now, after every gate, is the folder resolved: the root of the links, and the link's
        # own name under it. The root is asked for TOGETHER with the rule (write_root): what gate 2
        # looked at was another reading of it, made before the box was read and the order built.
        root, why = circle_links.write_root(target)
        if why or not root:
            return await self._refuse(target, session_id, tag, "mailbox_outside_root",
                                      {"order": order, "why": why or "the links' root does not resolve"})
        try:
            path = await asyncio.to_thread(self._write_order, root, target, order)
        except MailboxOutsideRoot as e:
            return await self._refuse(target, session_id, tag, "mailbox_outside_root",
                                      {"order": order, "why": str(e)})
        except Exception as e:
            return await self._refuse(target, session_id, tag, "delivery_failed",
                                      {"order": order, "why": f"{type(e).__name__}: {e}"})
        logger.info(f"[PRINCE] order '{name}' delivered to link '{target}' ({os.path.basename(path)})")
        return 1

    # ── INBOUND: a linked program -> a circle ─────────────────────────────────────────────────────

    async def _route_refusal(self, link: str, key: str) -> str:
        """Why the route (link -> circle `key`) is NOT admitted now, or ''. The same answer for an
        envelope and for the patrol, given before any queue is consumed and before anything is taken."""
        if self.garrison is None or self.session_queue is None:
            return "the Prince has no Garrison or no queue"
        _, why = circle_links.write_root(link)
        if why:
            return f"link '{link}' is not active ({why})"
        try:
            import circle_pro
        except Exception as e:
            # A catalogue that does not load (a spec that refuses to be built) left the Garrison
            # without watches at the start. Here it is ONE more reason, said once in the Tower:
            # until round 6 the import stood outside every try, and each round logged an ERROR.
            return f"the catalogue of the circles does not load ({type(e).__name__}: {e})"
        try:
            spec = circle_pro.spec(key)
        except Exception as e:
            return f"the route names '{key}', which is not in the catalogue ({e})"
        if spec.trigger_source != GARRISON_SOURCE or not (spec.trigger_cooldown or 0) > 0:
            return (f"circle '{key}' declares no trigger with a cooldown: a linked program can answer an "
                    f"order with an envelope, and without a cooldown that ring pays a circle at every round")
        if key not in PAYLOAD_OK:
            return f"circle '{key}' has no rule for what its envelopes must carry"
        try:
            watched = self.garrison.watched(key)
        except Exception as e:
            return f"the Garrison cannot be asked ({e})"
        if not watched:
            return f"the Garrison does not watch circle '{key}'"
        if not await self._box_registered(spec.box):
            return f"box '{spec.box}' of circle '{key}' is not registered"
        return ""

    async def admitted(self) -> dict:
        """{link: {kind: the spec of the circle}} for the routes admitted NOW. A route that is not is
        said once in the Tower (route_not_admitted), except for a link that is simply not active:
        the start has said that already, in the log."""
        out: dict = {}
        for (link, kind), key in ROUTES.items():
            why = await self._route_refusal(link, key)
            if not why:
                import circle_pro                        # it loads: _route_refusal has just asked it
                out.setdefault(link, {})[kind] = circle_pro.spec(key)
                # admitted: if it is refused again, that is said again (like every reason said once)
                self._unsay(link, f"route-{kind}", "route_not_admitted")
            elif not why.startswith(f"link '{link}' is not active"):     # that reason alone, not a text that holds it
                # what the Garrison already holds for that circle stays held: the patrol does not look at it
                await self._say_once(link, f"route-{kind}", "route_not_admitted",
                                     {"kind": kind, "why": why, "held": self._held(key)})
        return out

    def release_at_start(self) -> list:
        """THE START: the live receipts that no queue of the Garrison names are RELEASED (dafare
        273, step 3c). Called once by the Dragon, when it builds the Prince: the Garrison is loaded,
        no opening of this process exists yet and the queue of the sessions is empty — so a receipt
        in k2/received/ that no queue names is one K2 has finished with (the opening it belonged to
        was given out and saved before a stop, or its envelope never reached a queue).

        ONLY IF THE GARRISON LOADED EVERYTHING IT FOUND (Garrison.loaded_whole): a state file that
        was skipped or read by halves may name them, and then NOTHING is released and the start
        says it could not decide, with the name of the file. As long as that file stays as it is
        this holds at every start: repairing it or removing it is the operator's.
        A release that turns out wrong is not a loss: the age of a released receipt starts NOW, it
        stays in k2/done/ for the days that are kept, and whoever reads a receipt looks there too
        (_read_receipt). A link that becomes active without a restart waits for the next start.

        Returns the notes (one per link that had something to say); they are logged here and
        archived in the Tower at the first round. Never raises."""
        notes: list = []
        try:
            if self.garrison is None:
                return notes
            whole = bool(getattr(self.garrison, "loaded_whole", False))
            problems = list(getattr(self.garrison, "load_problems", ()) or ())
            no_state = int(getattr(self.garrison, "loaded_files", 0) or 0) == 0
            named: set = self._named_by_a_queue() if whole else set()
            for link in circle_links.active():
                root, why = circle_links.write_root(link)
                if why or not root:
                    continue
                try:
                    live = _live_receipts(root, link)
                    loose = [n for n in live if n not in named]
                    if not loose:
                        continue
                    if not whole:
                        note = {"link": link, "reason": "receipts_not_released_at_start", "live": len(live),
                                "why": ("the Garrison did not load every saved state whole, so what its queues "
                                        "name is not known: nothing was released. Repair or remove: "
                                        + "; ".join(problems[:NAMES_IN_TOWER]))}
                        logger.warning(f"[PRINCE] link '{link}': {len(live)} live receipt(s), NONE released at "
                                       f"the start — {note['why']}")
                    else:
                        released, failed = _release(root, link, loose)
                        note = {"link": link, "reason": "receipts_released_at_start", "released": len(released),
                                "not_released": len(failed), "names": released[:NAMES_IN_TOWER],
                                "names_omitted": max(0, len(released) - NAMES_IN_TOWER),
                                "why": ("no queue of the Garrison names them"
                                        + ("; NO SAVED STATE WAS FOUND: a first start, or a state folder that "
                                           "is not the one of before" if no_state else "")
                                        + f"; they stay in {K2_DIR}/{DONE}/ and can still be read from there")}
                        logger.warning(f"[PRINCE] link '{link}': {len(released)} live receipt(s) released at the "
                                       f"start ({len(failed)} could not be) — {note['why']}")
                    notes.append(note)
                except Exception as e:
                    logger.error(f"[PRINCE] link '{link}': the receipts left by the run before could not be "
                                 f"looked at: {type(e).__name__}: {e}")
                    notes.append({"link": link, "reason": "receipts_not_released_at_start",
                                  "why": f"the slot could not be read: {type(e).__name__}: {e}"})
        except Exception as e:
            logger.error(f"[PRINCE] release_at_start failed: {type(e).__name__}: {e}")
        self._start_notes.extend(notes)
        return notes

    async def relay_inbound(self) -> int:
        """Read what the admitted links published, and queue the circles that open. Returns how many
        requests were queued. Never raises: one link that fails does not stop the others.

        THE ORDER OF A ROUND:
          1. THE RECOVERY, for every ACTIVE link — also one whose route is not admitted, whose
             to_k2/ is empty or whose slot is full (_recover_slot). It never signals.
          2. the look in to_k2/: no candidate, and the link is done for this round;
          3. how many takes: the least of the envelopes per round, the allowance (if armed), the
             room in the Garrison's queue and what the slot's threshold still lets in;
          4. the takes, one at a time."""
        queued = 0
        while self._start_notes:                         # what the start found, said in the Tower once
            note = self._start_notes.pop(0)
            # one entry per reason, like every refusal said once (round 5: the two notes of a start
            # shared the slug `inbound-<link>-start`, and the Tower kept the second)
            await self._refuse_inbound(note.get("link", "?"), "start", note.get("reason", "?"), note,
                                       entry=f"start-{note.get('reason', '?')}")
        for link in circle_links.active():
            try:
                await self._recover(link)
            except Exception as e:
                logger.error(f"[PRINCE] recovery failed for link '{link}': {type(e).__name__}: {e}")
        try:
            routes = await self.admitted()
        except Exception as e:
            logger.error(f"[PRINCE] relay_inbound: the admission failed: {type(e).__name__}: {e}")
            return 0
        for link, kinds in routes.items():
            try:
                queued += await self._relay_inbound_link(link, kinds)
            except Exception as e:
                logger.error(f"[PRINCE] relay_inbound failed for link '{link}': {type(e).__name__}: {e}")
                await self._refuse_inbound(link, "round", "internal_error",
                                           {"error": f"{type(e).__name__}: {e}"})
        return queued

    async def _recover(self, link: str) -> None:
        if self.garrison is None or self.session_queue is None:
            return                                       # this Prince does nothing inbound: it moves nothing
        root, why = circle_links.write_root(link)
        if why or not root:
            return
        sweep = link not in self._recovered
        try:
            refusals = await asyncio.to_thread(_recover_slot, root, link, sweep)
        except MailboxOutsideRoot as e:
            await self._say_once(link, "slot", "mailbox_outside_root", {"why": str(e)})
            return
        except PrivateUnavailable as e:
            await self._say_once(link, K2_DIR, "private_unavailable", {"why": f"{e}: nothing is taken in charge"})
            return
        if not any(r["reason"] == "leftover_not_removed" for r in refusals):
            self._recovered.add(link)                    # swept: its leftovers are not looked for again
        if any(r.get("left") for r in refusals):
            self._takes_left.add(link)
        else:
            self._takes_left.discard(link)
        for r in refusals:
            if r["taken"]:
                logger.warning(f"[PRINCE] envelope '{r['file']}' of link '{link}': {r['reason']}")
                # ITS OWN ENTRY, with the reason in the slug. The take's name is also the name of its
                # receipt, and since round 6 a refusal after the receipt is filed under that name:
                # a stop between that refusal and the settling made the recovery write «interrupted»
                # over it — the reason of the refusal was gone, and the count read as two
                # interruptions (round 7, Valkyrie and Freya).
                await self._refuse_inbound(link, r["file"], r["reason"], r, entry=f"{r['file']}-{r['reason']}")
            else:
                await self._say_once(link, r["file"], r["reason"], r, a_name=True)

    def _room(self, kinds: dict) -> Tuple[int, str, str]:
        """(how many envelopes the Garrison still takes for this link; and, when it takes none, the
        reason and its words). The kind of an envelope is not known before it is read: THE LEAST
        among the admitted routes of the link holds."""
        keys = sorted({spec.key for spec in kinds.values()})
        room = min(int(self.garrison.room(key)) for key in keys)
        if room > 0:
            return room, "", ""
        rows = [r for r in self.garrison.report() if r.get("spec_key") in keys]
        not_loaded = next((r["not_loaded"] for r in rows if r.get("not_loaded")), "")
        if not_loaded:
            return 0, "garrison_state_not_loaded", (
                f"the Garrison could not load the saved state of this link's circle ({not_loaded}): nothing "
                f"opens and nothing is taken in charge until that file is repaired or removed and K2 is "
                f"started again")
        if any(r.get("unsaved") for r in rows):
            return 0, "garrison_state_not_saved", (
                "the Garrison could not save its state: nothing opens and nothing more is taken in charge "
                "until it can")
        return 0, "queue_full", ("the Garrison's queue for this link is full: nothing more is taken in charge "
                                 "until a circle opens; the envelopes wait in to_k2/")

    async def _relay_inbound_link(self, link: str, kinds: dict) -> int:
        # The same question as the write, asked now: the root and the rule together.
        root, why = circle_links.write_root(link)
        if why or not root:
            return 0
        # ONE TAKE AT A TIME, also when it cannot go (21/12): the recovery of this round left a
        # take in k2/taken/ and said why in the Tower. Nothing is taken on top of it: k2/taken/
        # is outside the census, and a take per round would pile up there without a count.
        if link in self._takes_left:
            return 0
        # THE OPTION: an armed link is read only while its allowance lasts, and no more envelopes
        # are taken in charge in a round than it can still use.
        try:
            armed = await asyncio.to_thread(allowance, root, link)
        except MailboxOutsideRoot as e:
            await self._say_once(link, "slot", "mailbox_outside_root", {"why": str(e)})
            return 0
        except PrivateUnavailable as e:
            await self._say_once(link, K2_DIR, "private_unavailable", {"why": f"{e}: nothing is taken in charge"})
            return 0
        except (OSError, ValueError) as e:
            await self._say_once(link, "allowance", "allowance_unreadable",
                                 {"why": f"{e}: an allowance that cannot be counted is not unlimited"})
            return 0
        self._unsay(link, "allowance", "allowance_unreadable")   # it is read: unreadable again is said again
        limit = MAX_ENVELOPES_PER_ROUND
        if armed is not None:
            left = armed[0] - armed[1]
            if left <= 0:
                await self._say_once(link, f"allowance-{armed[0]}", "allowance_exhausted",
                                     {"granted": armed[0], "used": armed[1],
                                      "why": "the link is not read until it is armed again"})
                return 0
            limit = min(limit, left)
        # The allowance is not out — never armed, disarmed, armed again: the next time it runs out is
        # said again. (Round 6, the Lab's review: the entry is said once per total granted, and
        # `link disarm` + `link arm` with the same number gave the same total: the second time the
        # link stopped being read, the Tower said nothing.)
        for said in [s for s in self._said if s[0] == link and s[2] == "allowance_exhausted"]:
            self._said.discard(said)
        # THE LOOK: with no candidate in to_k2/ nothing is measured and nothing is asked.
        try:
            if not await asyncio.to_thread(_waiting, root, link):
                return 0
        except MailboxOutsideRoot as e:
            await self._say_once(link, "slot", "mailbox_outside_root", {"why": str(e)})
            return 0
        # THE DISK: one census per round and per link. What cannot be measured is not zero.
        try:
            census = await asyncio.to_thread(_census, root, link)
        except MailboxOutsideRoot as e:
            await self._say_once(link, "slot", "mailbox_outside_root", {"why": str(e)})
            return 0
        except OSError as e:
            await self._say_once(link, K2_DIR, "slot_not_measured",
                                 {"why": f"{type(e).__name__}: {e}: nothing is taken in charge until what K2 "
                                         f"wrote in the slot can be counted"})
            return 0
        self._unsay(link, K2_DIR, "slot_not_measured")
        budget = _budget(census)
        if budget <= 0:
            await self._slot_full(link, root, census)
            return 0
        self._unsay(link, K2_DIR, "slot_full")
        limit = min(limit, budget)
        own_uid = os.geteuid() if circle_links.distinct_users() else None
        queued = 0
        # ONE ENVELOPE AT A TIME: taken, read, signalled, settled — then the next. A process that dies
        # leaves ONE envelope «interrupted», not all those of the round.
        for _ in range(limit):
            # NOTHING IS TAKEN IN CHARGE THAT CANNOT BE QUEUED. At its ceiling the Garrison drops the
            # oldest envelope, and every drop would leave a live receipt nobody answers for. Asked
            # before EVERY take: this round is the only one that signals, and the patrol can only
            # make room. The envelopes already taken are never dropped; those still in to_k2/ are
            # the sender's, and wait until the queue opens — usually a cooldown, never a promised time.
            room, reason, why = self._room(kinds)
            if room <= 0:
                # said only if something WAITS (or if to_k2/ holds more entries than a round looks at:
                # then K2 cannot tell, and says it): a queue that is full with nothing behind it is not news
                if await asyncio.to_thread(_waiting, root, link):
                    await self._say_once(link, "queue", reason, {"why": why})
                break
            for reason in ("queue_full", "garrison_state_not_saved", "garrison_state_not_loaded"):
                self._unsay(link, "queue", reason)
            try:
                envelopes, refusals = await asyncio.to_thread(self._read, root, link, own_uid, 1)
            except MailboxOutsideRoot as e:
                await self._say_once(link, "slot", "mailbox_outside_root", {"why": str(e)})
                return queued
            took = len(envelopes)
            for r in refusals:
                if r["taken"]:
                    took += 1                            # it left to_k2/: it will not come back
                    logger.warning(f"[PRINCE] envelope '{r['file']}' of link '{link}' refused: {r['reason']}")
                    await self._refuse_inbound(link, r["file"], r["reason"], r)
                else:
                    # It is still where it was and will be there at the next round, a second from
                    # now: said ONCE for that name, not at every round (review of the 3b code, C3).
                    # THE THING SAID picks the memory, not the way it came: the read also says two
                    # conditions of the link — k2/ that is not K2's alone, the scan at its limit —
                    # under `k2` and `to_k2`, which no envelope is named (a name ends with .json).
                    # They went with the names and were said again with them (round 8, Valkyrie N1).
                    await self._say_once(link, r["file"], r["reason"], r,
                                         a_name=r["file"] not in (K2_DIR, TO_K2))
            for envelope in envelopes:
                try:
                    queued += await self._open_for(link, envelope, kinds, root, armed is not None)
                except Exception as e:                   # a bug on ONE envelope is that envelope's refusal
                    # FROM THE SIGNAL ON K2 does not know whether the envelope is in a queue: its
                    # receipt is NOT released here. It stays live until the next start.
                    logger.error(f"[PRINCE] envelope '{envelope.get('_file')}' failed: {type(e).__name__}: {e}")
                    # ONE ENTRY PER RECEIPT here too, as for a refusal before the signal (_open_for):
                    # two envelopes with one name that fail from the signal on were one entry, which
                    # named the receipt of the second alone (round 7: the twin of S3).
                    await self._refuse_inbound(link, envelope.get("_file", "?"), "internal_error",
                                               {"error": f"{type(e).__name__}: {e}",
                                                "receipt": envelope.get("_receipt", "")},
                                               entry=envelope.get("_receipt") or None)
                # Only now: the Garrison has the signal (and has saved it), or the Tower has the refusal.
                if not await asyncio.to_thread(_settle, root, link, envelope["_held"]):
                    # The take is not closed: the round STOPS here. The recovery of the next round
                    # writes its card and tries again; nothing more is taken on top of it now.
                    await self._say_once(link, envelope["_held"], "take_not_closed",
                                         {"why": f"the file could not be removed from {K2_DIR}/{TAKEN}/: the "
                                                 f"round stops here"}, a_name=True)
                    return queued
            if any(r.get("left") for r in refusals):
                # A take that was refused and could not be removed from k2/taken/: the round stops
                # here too, and nothing more is taken from this link while it is there (the
                # recovery says take_not_closed). Without this a round piled up to
                # MAX_ENVELOPES_PER_ROUND refused files in k2/taken/, outside every count.
                self._takes_left.add(link)
                break
            if not took:
                break                                    # nothing left to take in this round
        return queued

    async def _slot_full(self, link: str, root: str, census: dict) -> None:
        """The slot is at its threshold and envelopes wait: nothing is taken, it is said ONCE (the
        notice is armed again when the takes come back), and the slot is pruned by age, at most
        every PRUNE_FULL_EVERY_S. The patrol goes on, and the circles that open release."""
        await self._say_once(link, K2_DIR, "slot_full", {
            "live": census[RECEIVED]["files"], "released": census[DONE]["files"], "cards": census[REFUSED]["files"],
            "bytes": sum(census[n]["bytes"] for n in (RECEIVED, DONE, REFUSED)),
            "why": (f"what K2 wrote in the slot is at its threshold ({SLOT_MAX_BYTES} bytes, {SLOT_MAX_FILES} "
                    f"files): nothing is taken in charge, the envelopes wait in {TO_K2}/. `circle_king.py link "
                    f"clear {link}` removes what is released")})
        now = time.monotonic()
        last = self._full_pruned_at.get(link)
        if last is not None and now - last < PRUNE_FULL_EVERY_S:
            return
        self._full_pruned_at[link] = now
        before_ns = time.time_ns() - int(max(0.0, float(self.keep_days)) * 86_400 * 1e9)
        try:
            done = await asyncio.to_thread(prune_slot, root, link, before_ns)
            if done[DONE] or done[REFUSED]:
                logger.info(f"[PRINCE] link '{link}': slot full — pruned {done[DONE]} released receipt(s) and "
                            f"{done[REFUSED]} card(s) older than {self.keep_days:g} day(s)")
        except Exception as e:
            logger.warning(f"[PRINCE] link '{link}': slot full, and it could not be pruned: {type(e).__name__}: {e}")

    @staticmethod
    def _read(root: str, link: str, own_uid: Optional[int], limit: int = MAX_ENVELOPES_PER_ROUND):
        os.makedirs(root, exist_ok=True)
        return _read_slot(root, link, own_uid, limit)

    async def _box_registered(self, box: str) -> bool:
        if self.monk is None:
            return False
        try:
            reunion = await self.monk.get_reunion(box)
        except Exception as e:
            logger.warning(f"[PRINCE] box '{box}' not readable: {e} — denied (fail-closed)")
            return False
        return bool(reunion) and reunion.get("reunion_id") == box

    async def _open_for(self, link: str, envelope: dict, kinds: dict, root: str, armed: bool) -> int:
        """One envelope that has its receipt. REFUSED BEFORE THE SIGNAL — no route, a route that is
        not admitted now, a payload the circle does not read, the allowance that cannot be counted —
        its receipt is RELEASED and the Tower carries its name: no queue will ever name it. From the
        signal on, an error leaves the receipt live (the caller says it)."""
        kind, name, receipt = envelope["kind"], envelope["_file"], envelope["_receipt"]

        async def refused(reason: str, detail: dict) -> int:
            await asyncio.to_thread(_release, root, link, [receipt])
            # ONE ENTRY PER RECEIPT: the Tower merges by slug and keeps the last detail, so under the
            # sender's name alone two envelopes published with the same name were one entry, and the
            # receipt of the first was named nowhere (round 6, the Lab's review).
            return await self._refuse_inbound(link, name, reason, dict(detail, kind=kind, receipt=receipt),
                                              entry=receipt)

        spec = kinds.get(kind)
        if spec is None:
            known = (link, kind) in ROUTES
            logger.warning(f"[PRINCE] envelope '{name}' of link '{link}' opens nothing: "
                           f"{'its route is not admitted now' if known else 'no route for its kind'}")
            return await refused("route_not_admitted" if known else "unknown_kind", {})
        if not PAYLOAD_OK[spec.key](envelope["payload"]):
            logger.warning(f"[PRINCE] envelope '{name}' of link '{link}' does not carry what circle "
                           f"'{spec.key}' reads — nothing opens")
            return await refused("bad_payload", {"spec_key": spec.key})
        if armed:
            try:
                await asyncio.to_thread(_use, root, link)    # counted BEFORE the Garrison has it
            except Exception as e:
                logger.error(f"[PRINCE] envelope '{name}' of link '{link}': its allowance could not be "
                             f"counted ({type(e).__name__}: {e}) — nothing opens")
                return await refused("allowance_not_counted", {"error": f"{type(e).__name__}: {e}"})
        # The Garrison is given the receipt's NAME: what the circle will read is read back from the
        # receipt when it opens (request_from_opening).
        opening = self.garrison.signal(GARRISON_SOURCE, spec.key, payload={"receipt": receipt}, mittente=link)
        await self._report_dropped()
        if opening is None:
            # HELD — and if the Garrison could not save, held IN MEMORY ONLY: said in the Tower now,
            # once (21/12, found by the Lab's review). Until then it was said only when another
            # envelope waited behind this one: with one envelope alone the Tower was silent, and a
            # stop before the state could be saved lost its report without a word.
            try:
                unsaved = any(r.get("unsaved") for r in self.garrison.report() if r.get("spec_key") == spec.key)
            except Exception:
                unsaved = False
            if unsaved:
                await self._say_once(link, "queue", "garrison_state_not_saved", {
                    "receipt": receipt,
                    "why": ("the Garrison could not save its state: the envelope just taken in charge is held in "
                            "memory only — if K2 stops before the state can be saved its report opens no circle "
                            "(its receipt is released at the next start); nothing more is taken in charge until "
                            "the state can be saved")})
            logger.info(f"[PRINCE] {kind} from '{link}' -> Garrison '{spec.key}': held, no opening yet")
            return 0
        return await self.queue_opening(opening)

    async def patrol(self) -> int:
        """The Garrison's round, for the ADMITTED routes only. signal() looks only at the watch that
        has just received an envelope; a watch held by a cooldown that has expired receives nothing
        more if its source is silent, and without this round its envelopes would wait for the next
        one to arrive. A watch no admitted route feeds is not looked at: its queue is not opened and
        not consumed. Returns how many requests were queued. Never raises."""
        if self.garrison is None or self.session_queue is None:
            return 0
        queued = 0
        try:
            keys = sorted({spec.key for kinds in (await self.admitted()).values() for spec in kinds.values()})
            if keys:
                for opening in self.garrison.patrol(only=keys):
                    # One opening that fails does not lose the ones after it: the Garrison has
                    # already saved them as emptied. (The receipts of the one that failed stay
                    # live until the next start.)
                    try:
                        queued += await self.queue_opening(opening)
                    except Exception as e:
                        logger.error(f"[PRINCE] opening '{opening.spec_key}' of the patrol failed: "
                                     f"{type(e).__name__}: {e}")
        except Exception as e:
            logger.error(f"[PRINCE] patrol failed: {type(e).__name__}: {e}")
        return queued

    @property
    def keep_days(self) -> float:
        """How many days a slot keeps what K2 has finished with. ALWAYS a number of days
        (days_or_none): a full slot is pruned with it."""
        return self._keep_days

    @keep_days.setter
    def keep_days(self, value) -> None:
        # The Dragon assigns the Librarian's `links_keep_days` here, as it finds it. A value that
        # is not a number of days is NOT taken — the days stay what they were, and it is said:
        # until 21/12 (C1) a NaN or a negative read as «zero days» when a slot was full, and
        # everything released went; 1e300 raised out of the round.
        days = days_or_none(value)
        if days is None:
            logger.error(f"[PRINCE] keep_days {shown(value)} is not a number of days from 0 to {MAX_KEEP_DAYS:g}: "
                         f"not taken — the slots are still kept {self._keep_days:g} day(s)")
            return
        self._keep_days = days

    async def prune_links(self, keep_days: float) -> dict:
        """The Librarian's hook: prune k2/done/ and k2/refused/ of every link that is ACTIVE NOW (the
        slot of a link that is not is not touched: the same positive rule as the write). What is
        older than `keep_days` goes; the age is the time of the file (prune_slot). k2/received/ —
        the live receipts — is not touched at any age, so the Garrison is not asked anything.
        Returns {"removed": n, "errors": [...]}. Never raises."""
        out: dict = {"removed": 0, "errors": []}
        days = days_or_none(keep_days)
        if days is None:
            # When in doubt nothing is removed: a number that is not one is not «zero days».
            out["errors"].append(f"links: keep_days {shown(keep_days)} is not a number of days from 0 to "
                                 f"{MAX_KEEP_DAYS:g}: nothing pruned")
            return out
        self.keep_days = days                            # ONE number of days for the slots: the Librarian's
        before_ns = time.time_ns() - int(days * 86_400 * 1e9)
        for link in circle_links.active():
            root, why = circle_links.write_root(link)
            if why or not root:
                continue
            try:
                done = await asyncio.to_thread(prune_slot, root, link, before_ns)
                out["removed"] += done[DONE] + done[REFUSED]
                if done[DONE] or done[REFUSED]:
                    logger.info(f"[PRINCE] link '{link}': pruned {done[DONE]} released receipt(s) and "
                                f"{done[REFUSED]} card(s) older than {days:g} day(s)")
            except Exception as e:
                out["errors"].append(f"links: '{link}' not pruned: {type(e).__name__}: {e}")
        return out

    def _held(self, key: str) -> int:
        """How many envelopes the Garrison holds for circle `key` (0 if it cannot be asked)."""
        try:
            return sum(int(r.get("in_coda") or 0) for r in self.garrison.report() if r.get("spec_key") == key)
        except Exception:
            return 0

    def held_without_a_route(self) -> list:
        """[(circle, envelopes held)] for the queues the Garrison holds that no route of an ACTIVE
        link feeds: a watch of before the bridge (k1_tower), a link that was removed. They are not
        opened and not consumed; the start says them once. It looks at the links, not at the whole
        admission (that asks the Monk, and the start cannot wait for it): a queue behind a route of
        an active link that is NOT admitted — its box is not registered — is said by admitted(), in
        the Tower, with how many envelopes it holds. Never raises."""
        if self.garrison is None:
            return []
        try:
            fed = {key for (link, _), key in ROUTES.items() if circle_links.is_active(link)}
            return [(r.get("spec_key"), int(r.get("in_coda") or 0)) for r in self.garrison.report()
                    if int(r.get("in_coda") or 0) > 0 and r.get("spec_key") not in fed]
        except Exception as e:
            logger.error(f"[PRINCE] the Garrison's report is not readable: {e}")
            return []

    async def _say_once(self, link: str, what: str, reason: str, detail: dict, a_name: bool = False) -> None:
        """A refusal that would come back at every round of the Dragon is said ONCE by this Prince.

        ONE ENTRY OF THE TOWER PER (link, what, reason), as it is said once per (link, what, reason):
        the Tower merges by slug and keeps the LAST reason, so with the slug made of link and `what`
        alone a slot that was full and then could not be measured left one entry, «not measured»,
        and «slot full» was in the log only (21/12, found by the Lab's review). The reason is in
        the slug."""
        # TWO memories. What is said about a FILE'S NAME (`a_name`) is forgotten all at once when
        # there are ten thousand of them: a link can make up names without end. What is said about
        # a CONDITION of the link (its slot, its allowance, its queue, a route) is a handful per
        # link and is never forgotten, only taken back (_unsay) — until round 7 the two shared one
        # set, and ten thousand names made every condition be said again.
        said = self._said_names if a_name else self._said
        if (link, what, reason) in said:
            return
        if a_name and len(said) >= SAID_NAMES_MAX:
            said.clear()
        said.add((link, what, reason))
        logger.warning(f"[PRINCE] link '{link}': {reason} — {detail.get('why', '')}")
        await self._refuse_inbound(link, what, reason, detail, entry=f"{what}-{reason}")

    def _unsay(self, link: str, what: str, reason: str) -> None:
        """The condition is over: the next time it comes back it is said again."""
        self._said.discard((link, what, reason))

    async def queue_opening(self, opening) -> int:
        """Build the request of an opening and queue it. ONE road for the two callers: the envelope
        that opens (here) and the Dragon's patrol (a cooldown that expired while nothing arrived).

        THE GARRISON GAVE THE OPENING, SO IT SAVED IT (an opening that is not saved does not exist):
        ITS queue names these receipts no more. When the Prince has finished with the opening — its
        request is queued, or it cannot be built — ALL its receipts are RELEASED, the ones that were
        read and the ones left out — but not one that ANOTHER queue of the Garrison still names
        (_release_opening). What was left out is not opened again and the allowance is
        not given back: one entry in the Tower PER OPENING says how many and which."""
        names = [p.get("receipt") for p in opening.payloads if isinstance(p, dict)]
        # ONE sender per opening: ROUTES gives one link to a circle, and request_from_opening()
        # refuses a mixed opening. The release goes in the slot of the FIRST sender: the day a
        # circle has two, it goes per sender (each receipt is in its sender's slot) — a receipt
        # of another sender would only stay live until the next start, and be said.
        link = next((m for m in opening.mittenti if m), "")
        await self._report_not_durable(opening.spec_key)
        try:
            req = self.request_from_opening(opening)
        except Exception as e:
            logger.error(f"[PRINCE] opening '{opening.spec_key}' cannot be built, "
                         f"{len(opening.buste)} envelope(s) lost: {e}")
            unreadable = list(getattr(e, "unreadable", ()) or ())
            if self.tower is not None:
                # A Tower that cannot answer does not keep the receipts live (21/12, found by the
                # Lab's review): the release below is what «the Prince has finished» means.
                try:
                    await self.tower.report_failure(
                        "garrison_overflow", slug=f"garrison-build-{opening.spec_key}-{int(opening.ts)}",
                        reason="opening_not_buildable",
                        detail={"spec_key": opening.spec_key, "envelopes": len(opening.buste), "error": str(e),
                                "receipts_unreadable": len(unreadable), "names": unreadable[:NAMES_IN_TOWER],
                                "names_omitted": max(0, len(unreadable) - NAMES_IN_TOWER)})
                except Exception as te:
                    logger.error(f"[PRINCE] the opening that cannot be built was not archived in the Tower: {te}")
            await self._release_opening(link, names)
            return 0
        await self.session_queue.put(req)
        logger.info(f"[PRINCE] circle '{opening.spec_key}' queued (session={req.session_id[:8]}, "
                    f"{len(opening.buste)} envelope(s))")
        await self._release_opening(link, names)
        notes = self._notes.pop(req.session_id, {})
        for what, reason, why in (
                ("left_out", "reports_left_out",
                 f"one circle reads {MAX_FUSED_BYTES} bytes of reports at most (the sum of their texts; the "
                 f"lines between them come on top); they are not opened again, and they stay in "
                 f"{K2_DIR}/{DONE}/ until they are pruned"),
                ("unreadable", "receipts_unreadable",
                 f"neither in {K2_DIR}/{RECEIVED}/ nor in {K2_DIR}/{DONE}/, or not an envelope: the circle "
                 f"opened without them")):
            listed = notes.get(what) or []
            if listed and self.tower is not None:
                try:
                    await self.tower.report_failure(
                        "garrison_overflow", slug=f"garrison-{what}-{opening.spec_key}-{req.session_id[:8]}",
                        reason=reason,
                        detail={"spec_key": opening.spec_key, "session_id": req.session_id, what: len(listed),
                                "names": listed[:NAMES_IN_TOWER],
                                "names_omitted": max(0, len(listed) - NAMES_IN_TOWER), "why": why})
                except Exception as te:
                    logger.error(f"[PRINCE] '{reason}' of a queued circle was not archived in the Tower: {te}")
        return 1

    async def _release_opening(self, link: str, names: list) -> None:
        root, why = circle_links.write_root(link) if link else ("", "an opening with no sender")
        if why or not root:
            logger.warning(f"[PRINCE] {len(names)} receipt(s) of link '{link}' not released ({why}): they "
                           f"stay live until the next start")
            return
        # A receipt ANOTHER queue of the Garrison still names is not released (21/12, round 5,
        # Freya): the opening's own queue is empty and saved, but an orphan — the state of a circle
        # that is not watched today — may name the same receipt, and once in done/ it is pruned by
        # age while that queue still wants it. The same rule as release_at_start().
        held = self._named_by_a_queue()
        kept = sorted(n for n in names if isinstance(n, str) and n in held)
        if kept:
            logger.warning(f"[PRINCE] {len(kept)} receipt(s) of link '{link}' stay live: another queue of the "
                           f"Garrison still names them ({', '.join(kept[:NAMES_IN_TOWER])})")
        await asyncio.to_thread(_release, root, link, [n for n in names if isinstance(n, str) and n not in held])

    def _named_by_a_queue(self) -> set:
        """The names of the receipts that some queue of the Garrison names NOW, watched or orphan."""
        named: set = set()
        if self.garrison is None:
            return named
        for queue in self.garrison.queued().values():
            for busta in queue:
                payload = busta.get("payload") if isinstance(busta, dict) else None
                name = payload.get("receipt") if isinstance(payload, dict) else None
                if isinstance(name, str):
                    named.add(name)
        return named

    def request_from_opening(self, opening):
        """The ONLY builder of a session request from an opening of the Garrison.

        N envelopes -> ONE request. A circle with no fusion rule here does not open with data put
        together at random: it raises, and the caller archives the loss. The envelopes of one opening
        come from ONE sender, the link of the route: a mixed opening is refused."""
        from circle_dragon import CircleRequest
        import circle_pro

        key = opening.spec_key
        links = sorted(link for (link, _), k in ROUTES.items() if k == key)
        if key != "outpost_report" or not links:
            raise KeyError(f"circle {key!r} has no fusion rule in request_from_opening(): "
                           f"{len(opening.buste)} envelope(s) were not fused. Add the rule here, "
                           f"with the route and the catalogue entry that declares the trigger.")
        senders = sorted(set(opening.mittenti))
        if len(senders) != 1 or senders[0] not in links:
            raise ValueError(f"an opening of {key!r} with envelopes from {senders}: one sender per "
                             f"route ({links}), a mixed opening is not fused")
        # What the circle reads comes from the RECEIPTS, the exact bytes K2 took in charge: the
        # Garrison held their names. A receipt that cannot be read back is a report that is not there.
        root, why = circle_links.write_root(senders[0])
        if why or not root:
            raise ValueError(f"link '{senders[0]}' is not active now ({why}): its receipts are not read")
        # ONE circle reads MAX_FUSED_BYTES at most, and the reading stops at the first report that does
        # not fit: an opening of two hundred envelopes of a megabyte each does not read two hundred
        # megabytes in the Dragon's round. (The first report is always read whole: it is one envelope.)
        # The limit is on the SUM OF THE TEXTS: what the circle reads has the lines between them on top.
        payloads = list(opening.payloads)
        pieces, size, left_out, unreadable = [], 0, [], []
        for n, p in enumerate(payloads):
            name = (p or {}).get("receipt", "") if isinstance(p, dict) else ""
            try:
                text = _read_receipt(root, senders[0], name).get("report", "")
            except (OSError, ValueError, TypeError, AttributeError, MailboxOutsideRoot) as e:
                # TypeError: a name that is not a text (a state file edited by hand)
                logger.warning(f"[PRINCE] a receipt of '{key}' cannot be read back: {e!r}")
                unreadable.append(str(name))
                continue
            if not isinstance(text, str) or not text.strip():
                unreadable.append(str(name))
                continue
            try:
                weight = len(text.encode("utf-8"))
            except UnicodeEncodeError:
                # A receipt taken before _report_text refused such a text (a lone surrogate): it is a
                # report that is not there, like every receipt that cannot be read — not the end
                # of the opening and of the reports beside it.
                unreadable.append(str(name))
                continue
            if pieces and size + weight > MAX_FUSED_BYTES:
                left_out = [str((q or {}).get("receipt", "") if isinstance(q, dict) else "")
                            for q in payloads[n:]]
                break
            pieces.append(text)
            size += weight
        report = _fuse_reports(pieces, senders[0], len(left_out))
        if not report:
            raise OpeningNotBuildable(
                f"none of the {len(opening.buste)} receipt(s) of {key!r} can be read back", tuple(unreadable))
        spec = circle_pro.spec(key)
        session_id = str(uuid.uuid4())
        if left_out or unreadable:
            self._notes[session_id] = {"left_out": left_out, "unreadable": unreadable}
        return CircleRequest(
            session_id=session_id, mode="pro_circle", spec_key=key,
            subject=spec.subject or "A report from a linked program",
            pro_inputs={"outpost_report": report},
            circle_context=opening.box,                  # from the spec, through the Garrison: never cabled here
            origin="prince",
        )

    async def _report_dropped(self) -> None:
        """What the Garrison dropped at its ceiling goes to the Tower, and it is not the Garrison
        that sends it (it knows nobody). One entry per watch: the Tower merges by slug and counts.
        The first reading only SEEDS: the counter is persisted, and after a restart it would look
        like a huge loss that did not happen now. Never raises."""
        try:
            rows = self.garrison.report()
        except Exception as e:
            logger.error(f"[PRINCE] the Garrison's report is not readable: {e}")
            return
        for r in rows:
            key, total = r.get("spec_key"), int(r.get("scartate") or 0)
            seen = self._dropped_seen.get(key, 0)
            self._dropped_seen[key] = max(seen, total)
            if not self._dropped_seeded or total <= seen:
                continue
            logger.warning(f"[PRINCE] Garrison '{key}': {total - seen} envelope(s) dropped at the "
                           f"ceiling (total {total})")
            if self.tower is not None:
                try:
                    await self.tower.report_failure(
                        "garrison_overflow", slug=f"garrison-{key}", reason="envelopes_dropped_at_ceiling",
                        detail={"spec_key": key, "dropped": total - seen, "dropped_total": total})
                except Exception as e:
                    logger.error(f"[PRINCE] the Garrison's drops were not archived in the Tower: {e}")
        self._dropped_seeded = True

    async def _report_not_durable(self, key: str) -> None:
        """An opening the Garrison saved but could not make durable (the fsync of its state folder
        failed) goes to the Tower: one entry per watch, the Tower merges by slug and counts. The
        Garrison knows nobody, so it only shows it in its report. Never raises."""
        try:
            why = next((r.get("not_durable") for r in self.garrison.report() if r.get("spec_key") == key), "")
        except Exception:
            return
        if not why:
            return
        logger.warning(f"[PRINCE] Garrison '{key}': the opening is saved but not durable ({why})")
        if self.tower is not None:
            try:
                await self.tower.report_failure(
                    "garrison_overflow", slug=f"garrison-not-durable-{key}", reason="opening_not_durable",
                    detail={"spec_key": key, "error": why,
                            "why": "the fsync of the Garrison's state folder failed after the rename: the "
                                   "circle opens; a stop of the machine before the disk writes the rename "
                                   "down could open it a second time"})
            except Exception as e:
                logger.error(f"[PRINCE] the opening that is not durable was not archived in the Tower: {e}")

    async def _refuse_inbound(self, link: str, name: str, reason: str, detail: dict,
                              entry: Optional[str] = None) -> int:
        """Archive one inbound refusal in the Tower (channel_failure). Returns 0. Never raises.
        `entry` is what names the entry in the Tower when it is not the file alone: `<what>-<reason>`
        for what is said once (_say_once), the receipt's name for a refusal after the receipt."""
        if self.tower is not None:
            try:
                name = _printable(name)                  # the Tower writes UTF-8: see _printable
                entry = name if entry is None else _printable(entry)
                slug = f"inbound-{link}-{entry}"
                # THE TOWER MERGES BY SLUG, after it has cut it at TOWER_SLUG_CHARS and turned every
                # character that is not a letter, a digit, `-` or `_` into `_`. Two refusals that
                # differ only in what is cut or turned became ONE entry, and the first was named
                # nowhere: two long names with the same beginning (round 4, the Lab), a link with a
                # long name, `report.1.json` beside `report_1.json` (round 5). When the slug would
                # lose something, a digest of the whole goes right after `inbound-`, where no
                # length can push it out. The ONE `.json` the name ends with is not counted as a loss;
                # a `.json` in the middle is (round 6: `replace` took out every one, and `a.json.json`
                # beside `a_json.json` were one entry again). The name is the head of the entry (what
                # follows it, in an entry said once, is `-<reason>`) or its tail (a receipt's name).
                plain = entry
                if entry.startswith(name):
                    plain = name.removesuffix(".json") + entry[len(name):]
                elif entry.endswith(name):               # a receipt: `<stamp>-<random>-<name>`
                    plain = entry[:len(entry) - len(name)] + name.removesuffix(".json")
                plain = f"{link}-{plain}"
                if len(slug) > TOWER_SLUG_CHARS or any(not (c.isalnum() or c in "-_") for c in plain):
                    digest = hashlib.sha256(f"{link}-{entry}".encode("utf-8", "replace")).hexdigest()[:12]
                    slug = f"inbound-{digest}-{link}-{entry}"
                await self.tower.report_failure(
                    INBOUND_CATEGORY, slug=slug, reason=reason,
                    detail=dict(detail, link=link, file=name))
            except Exception as e:
                logger.error(f"[PRINCE] inbound refusal '{reason}' not archived in the Tower: {e}")
        return 0

    async def _refuse(self, target: str, session_id: str, tag: str, reason: str, detail: dict) -> int:
        """Archive one refusal in the Tower. Returns 0, so a gate can `return await self._refuse(...)`."""
        if tag.isdigit():
            logger.warning(f"[PRINCE] command {tag} for '{target}' dropped: {reason}")
        if self.tower is not None:
            try:
                await self.tower.report_failure(
                    TOWER_CATEGORY, slug=f"{target}-{session_id[:8]}-{tag}", reason=reason,
                    detail=dict(detail, target=target))
            except Exception as e:
                logger.error(f"[PRINCE] refusal '{reason}' not archived in the Tower: {e}")
        return 0

    @staticmethod
    def _write_order(root: str, link: str, order: dict) -> str:
        """One order, one file, published whole, in <root>/<link>/king_to_kingdom/ and nowhere else.

        The folder is reached with _entered(): from the root, one step at a time, never through a
        symlink. The file is then created and renamed INSIDE the folder that was entered, by its
        descriptor — so a folder swapped for a symlink between the check and the write changes
        nothing. (Before 20/12 this was makedirs + open on a path checked once at the start:
        review of step 3a, D2.)

        Whole: written under a .tmp name (O_EXCL: never over a file that is there) and renamed, so
        the reader never sees half an order. A .tmp that could not be finished is removed."""
        name = f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}-{order.get('type', 'order')}.json"
        if os.sep in name or "\x00" in name:
            raise ValueError(f"the order's type is not a file name: {order.get('type')!r}")
        if not link or os.sep in link or link in (".", ".."):
            raise ValueError(f"not a link's name: {link!r}")
        os.makedirs(root, exist_ok=True)
        with _entered(root, link, INBOX) as here:
            tmp = name + ".tmp"
            out = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o666, dir_fd=here)
            try:
                with os.fdopen(out, "w", encoding="utf-8") as f:
                    json.dump(order, f, ensure_ascii=False)
                os.replace(tmp, name, src_dir_fd=here, dst_dir_fd=here)
            except BaseException:
                try:
                    os.unlink(tmp, dir_fd=here)
                except OSError:
                    pass
                raise
            return os.path.join(root, link, INBOX, name)
