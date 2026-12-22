#!/usr/bin/env python3
"""
circle_king.py — Talk to Kingdom 2 (The Circle) WITHOUT writing JSON by hand.

The Kingdom reads orders as .json files in the mailbox. Writing that JSON by hand is
fiddly and error-prone (one wrong quote and the order is unreadable). This little tool
writes a correct order file for you. Until the Princess exists, this is how the King
speaks comfortably.

Usage (run from the same folder as the Kingdom):
    python circle_king.py note "focus on the pricing question"# leave the Kingdom a note (logged only)
    python circle_king.py main "your question"               # Main Circle (Oracle-Elder-Kid-Oracle)
    python circle_king.py kid "describe the problem"          # Kid Circle (auto-healing / manual)
    python circle_king.py training "subject"                  # Training Circle (Elder-led, high Muse priority)
    python circle_king.py elder "subject"                     # Elder Circle: Elder opens, Kid hits it (ex "Analysis")
    python circle_king.py elder --kingdom                     # Elder Circle on the Kingdom's data (loads them itself)
    python circle_king.py super "subject"                     # Super Circle (Elder Circle + Kid Circle, 6 turns)
    python circle_king.py inbox                                # read what the Kingdom wrote to you
    python circle_king.py status                                # quick look at the mailbox
    python circle_king.py box list|create|info|export|import   # memory-box management
    python circle_king.py prune                                 # trigger the Librarian's cleanup pass now
    python circle_king.py stats                                 # DB/disk row counts the Librarian tracks (read-only)
    python circle_king.py tower [category] [--full]            # archived failures: slug, count, reason, who (read-only)
    python circle_king.py link status|arm|disarm                # the linked programs, and the allowance of their envelopes
    python circle_king.py link clear <name> [--older-than N]    # remove what K2 has finished with in a link's slot

Removed (K1-only concepts, no longer exist in K2 as of the Ranger/Witch/
Circle_Pyramid split): council, reflect, rule, unrule, journal. K2 has no
routine/reflection council and no Journal — see BRIEF_k1_chat.md if you're
looking for the equivalent on the K1 side.

It never writes malformed JSON, so you won't hit the "ordine illeggibile" trap.
"""
import os, sys, json, glob, time
# The single table of K2's paths. A module with no dependencies: importing it
# cannot break anything, and it is what lets preflight.py and the
# benches read the SAME fallbacks that this file uses.
from circle_paths import circle_path

# Load the .env so we read the SAME mailbox (CIRCLE_MAIL_DIR) the daemon uses — otherwise
# the King writes to one mailbox and the Kingdom listens at another, and orders are never
# seen. (03/10: it said KINGDOM_MAIL_DIR, the name K2 had before 03/08 — DA_FARE §26.
# Until 31/10 in K2 KINGDOM_MAIL_DIR was K1's address for the Prince; today it no longer exists.)
def _load_dotenv():
    path = os.getenv("CIRCLE_ENV_FILE", ".env.k2")
    if not os.path.exists(path):
        return
    try:
        from dotenv import load_dotenv
        load_dotenv(path); return
    except Exception:
        pass
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("export "):
                    # `export X=...` is syntax that the primary accepts: without this
                    # row the key literally became "export X" (garbage) and
                    # the real variable stayed UNSET.
                    line = line[7:].lstrip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), _taglia_commento(v))
    except Exception:
        pass

_load_dotenv()


def _monk_db() -> str:
    """The path of the Monk's DB, resolved in ONE place only.

    Before, these two lines were copied NINE times in this file, with the
    default "data2/monk2.db" — while circle_dragon.py had a different one
    ("data2/circle_sessions.db"). With KINGDOM_DB set the difference is not
    visible; without it, the CLI and the Dragon open two different files and the only
    symptom is that `box list` does not show the boxes you have just created.
    The default now lives in circle_monk.DEFAULT_DB_PATH, in the module that
    owns the DB, and both of them take it from there."""
    return circle_path("CIRCLE_KINGDOM_DB")

# Command definitions (note, job, main, kid, training, elder, super) live
# in k2_commands.py, shared with princess.py — one implementation, not two.
# batch/inbox/status/hermit/box stay here (local reads/CSV logic, not
# order-building). The mailbox is CIRCLE_MAIL_DIR, read through circle_path()
# by both circle_dragon.py (the daemon) and this CLI — one source, nothing to
# keep matching by hand. (03/10: it said here "circle_dragon.py reads
# KINGDOM_MAIL_DIR directly": false since 03/08, DA_FARE §26.)
import k2_commands as _k2
import re as _re_mod


_re_commento = _re_mod.compile(r"\s#")
_re_virgolette = _re_mod.compile(r"^([\"\'])(.*)\1\s*(?:#.*)?$")


def _taglia_commento(v: str) -> str:
    """Strips an inline comment WITHOUT amputating a `#` inside the value.

    03/08 — the copies of this function cut at the first `#` wherever it
    was, and so they DIVERGED FROM THE PRIMARY: python-dotenv on `X=/data/box#1`
    gives `/data/box#1`, the fallback gave `/data/box`. The same `.env` produced
    two different Kingdoms depending on whether a library was installed or not —
    correctness-that-depends-on-startup, which here is a defect by definition.

    03/08, final audit — the QUOTES too: the primary, on
    `X="a # b"` (or single quotes), keeps `a # b` whole; the cut on `\\s#`
    done BEFORE stripping the quotes amputated it to `a`. A value
    entirely between quotes is verbatim, and a comment AFTER the closing
    quote is dropped. Declared subset: no escapes (the `\\n` that the primary
    expands inside double quotes) — the project's `.env` files don't use them, and the guard
    [5-quater] tests this contract, primary in hand, on ALL the copies.

    NO `startswith("#")` branch. The three path tables have it, and
    it is right THERE: a value that starts with `#` is almost certainly a
    badly commented line, and for a path it is better to fall back on the
    declared fallback. But HERE there is no fallback to fall back on, and the job
    of this function is to imitate python-dotenv, which on `X=# testo` keeps
    `"# testo"`.
    """
    v = v.strip()
    if len(v) >= 2 and v[0] in "\"'":
        _m = _re_virgolette.match(v)
        if _m:
            return _m.group(2)
    return _re_commento.split(v, maxsplit=1)[0].strip().strip('"').strip("'")



MAIL = circle_path("CIRCLE_MAIL_DIR")   # same source as circle_dragon.py: there is no longer a default to keep matched
INBOX = os.path.join(MAIL, "king_to_kingdom")          # where the King drops orders
OUTBOX = os.path.join(MAIL, "kingdom_to_king")         # where the Kingdom writes to the King


def _write(order: dict, seq: int = None, quiet: bool = False):
    os.makedirs(INBOX, exist_ok=True)
    stamp = int(time.time() * 1000)
    name = f"order_{stamp}.json" if seq is None else f"order_{stamp}_{seq:05d}.json"
    path = os.path.join(INBOX, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(order, f, ensure_ascii=False)
    if not quiet:
        print(f"✅ Ordine inviato: {order}")
        print(f"   ({path})")
    return path


def cmd_list(_):
    """Show every K2 command, same list Pet/Princess use — mostly for
    parity, since --help (this file's docstring) already covers the CLI."""
    from kingdom_manifest import Registry
    reg = Registry()
    reg.register(_k2.KINGDOM)
    print(reg.cli_help("k2"))


def cmd_note(args):
    cmd = _k2.KINGDOM.by_name("note")
    order = cmd.build(args, trust_paths=True)
    if order is None:
        print(f'Scrivi il testo della nota: python circle_king.py {cmd.usage}')
        return
    _write(order)


def cmd_inbox(_):
    files = sorted(glob.glob(os.path.join(OUTBOX, "*.json")))
    if not files:
        print("(nessun messaggio dal Regno)")
        return
    print(f"📬 {len(files)} messaggi dal Regno:\n")
    for fp in files:
        try:
            m = json.load(open(fp, encoding="utf-8"))
            kind = m.get("kind", m.get("type", "?"))
            msg = m.get("message", m.get("text", ""))
            print(f"  • [{kind}] {msg}")
        except Exception:
            print(f"  • (illeggibile: {os.path.basename(fp)})")


def cmd_status(_):
    pend = len(glob.glob(os.path.join(INBOX, "*.json")))
    out = len(glob.glob(os.path.join(OUTBOX, "*.json")))
    print(f"Ordini in attesa di lettura dal Regno: {pend}")
    print(f"Messaggi del Regno per te: {out}")
    print(f"(cartella posta: {os.path.abspath(MAIL)})")


def cmd_prune(_):
    """Trigger the Librarian's cleanup pass now, instead of waiting for the
    periodic trigger (every KINGDOM2_LIBRARIAN_TRIGGER_EVERY_N sessions —
    default 100). Fire-and-forget via the mailbox, same as 'force_muse':
    this CLI process never touches the Librarian's SQLite files directly —
    only the running Dragon does, avoiding two processes racing on the
    same DB (see circle_librarian.py's OWN CONNECTIONS invariant)."""
    _write({"type": "prune", "origin": "king"})
    print("📚 Ordine di potatura inviato al Bibliotecario (asincrono).")
    print("   Se il Librarian non è attivo (KINGDOM2_LIBRARIAN=0) l'ordine viene ignorato.")


def cmd_stats(_):
    """Read-only DB/disk stats — same pattern as 'box info'/'box export':
    a fresh, short-lived connection straight to the same files the Dragon
    uses, NOT a mailbox round-trip (nothing here needs the live daemon —
    Librarian.db_stats() never writes, so a second connection alongside
    the Dragon's is safe, same reasoning already used for box info)."""
    import asyncio
    _load_dotenv()
    async def _stats():
        from circle_librarian import Librarian, LibrarianConfig
        lib = Librarian(
            LibrarianConfig(),
            alchemist_db=circle_path("CIRCLE_ALCH_DB"),
            # Goes through _monk_db() like the other nine places in this file. It was
            # "data2/circle_sessions.db": with the variable unset, `box stats` looked at a
            # DIFFERENT file from the one every other box command writes — and the symptom
            # would have been "the box commands have no effect", with the cause in a default.
            monk_db=_monk_db(),
            transcript_dir=circle_path("CIRCLE_TRANSCRIPT_DIR"),
            tower_dir=circle_path("KINGDOM2_TOWER_DIR"),
            mail_dir=MAIL,
        )
        stats = await lib.db_stats()
        for section, data in stats.items():
            if isinstance(data, dict):
                print(f"\n── {section.upper()} ({data.get('file_mb', '?')} MB) ──")
                for k, v in data.items():
                    if k != "file_mb":
                        print(f"   {k}: {v}")
            else:
                print(f"{section}: {data}")
    asyncio.run(_stats())
    return 1 if _links_stats() else 0


def _links_stats():
    """The slots of the linked programs (CIRCLE_LINKS), for `stats`. A PURE READ: it makes no folder
    and moves nothing. What the Garrison holds is the Dragon's to know, not this command's.
    Returns how many things it could NOT read (a slot, an allowance): `stats` exits 1 then, as
    `link status` does — a number that is not there must not look like a zero to whoever calls."""
    import circle_links
    import prince
    unreadable = 0
    declared = circle_links.declared()
    if not declared:
        return unreadable
    print("\n── LINKS ──")
    for name in declared:
        root, why = circle_links.write_root(name)
        if why:
            print(f"   {name}: NOT active — {why}")
            continue
        try:
            st = prince.slot_stats(root, name)
        except (OSError, prince.MailboxOutsideRoot) as e:
            print(f"   {name}: active — its slot cannot be read ({type(e).__name__}: {e})")
            unreadable += 1
            continue
        if not st["created"]:
            print(f"   {name}: active — slot not created yet")
            continue
        print(f"   {name}: active")
        capped = (f" (only the first {prince.MAX_SCANNED_PER_ROUND} entries are looked at)"
                  if st["waiting_capped"] else "")
        print(f"      to_k2/ envelopes waiting: {st['waiting']}{'+' if st['waiting_capped'] else ''}{capped}")
        # «released», never «read»: done/ means K2 has finished with a receipt, not that a circle read it.
        for folder, what in ((prince.TAKEN, "being taken in charge"), (prince.RECEIVED, "LIVE receipts"),
                             (prince.DONE, "RELEASED receipts"), (prince.REFUSED, "cards of refused takes")):
            f = st.get(folder)
            if f is None:
                print(f"      k2/{folder}/ ({what}): not created yet")
                continue
            print(f"      k2/{folder}/ ({what}): {f['files']} file(s), {f['bytes']} bytes")
        if "left" in st:
            over = st["over"]
            if over["bytes"] or over["files"]:
                print(f"      threshold: OVER by {over['bytes']} bytes and {over['files']} file(s) — nothing is "
                      f"taken in charge; `link clear {name}` removes what is released")
            elif not st.get("takes", 1):
                # THE reason that holds: no file left, or bytes for less than one envelope (round 7:
                # with the files at their threshold the line gave the bytes as the reason).
                why = ("no file left" if not st["left"]["files"]
                       else f"less than one envelope ({prince.MAX_ENVELOPE_BYTES} bytes)")
                print(f"      threshold: {st['left']['bytes']} bytes and {st['left']['files']} file(s) left, "
                      f"{why} — nothing is taken in charge; `link clear {name}` removes what is released")
            else:
                print(f"      threshold: {st['left']['bytes']} bytes and {st['left']['files']} file(s) left "
                      f"(of {prince.SLOT_MAX_BYTES} and {prince.SLOT_MAX_FILES}; one report read by a circle is "
                      f"{prince.MAX_FUSED_BYTES} bytes of texts at most)")
        try:
            armed = prince.allowance(root, name, create=False)
            print("      allowance: " + ("not armed" if armed is None
                                         else f"{armed[0] - armed[1]} envelope(s) left of {armed[0]}"))
        except (OSError, ValueError, prince.MailboxOutsideRoot) as e:
            print(f"      allowance: CANNOT BE READ ({type(e).__name__}: {e})")
            unreadable += 1
    return unreadable




def cmd_tower(args):
    """Reads K2's Tower of failures. READ-ONLY, no round-trip.

    Why it exists: since 05/08 the Notary sends every failed circle to the Tower, and
    deduplication by slug raises `count` — so "thirty circles stopped by the
    Kid" is already a folder with `count: 30`. But without this command it was a
    thing the King *could* see by opening JSON files by hand, inside a tool
    built precisely to talk to the Kingdom *without writing JSON by hand*. An external
    audit pointed it out, and was right: observability that nobody
    looks at is not observability.

    It is NOT a threshold and NOT an alarm, on purpose: you do not invent an
    alarm before you have data. This is the table on which the data can be seen.

    Usage:
      python circle_king.py tower                 # everything, most recent first
      python circle_king.py tower session_failure # one category only
      python circle_king.py tower --full          # with the full detail
    """
    _load_dotenv()
    from circle_tower import CircleTower, CATEGORIES
    categoria = "all"
    pieno = "--full" in args
    for a in args:
        if not a.startswith("-"):
            categoria = a
            break
    if categoria != "all" and categoria not in CATEGORIES:
        print(f"Categoria sconosciuta: {categoria!r}. Ammesse: {list(CATEGORIES)} "
              f"(oppure niente = tutte).")
        return
    voci = CircleTower(circle_path("KINGDOM2_TOWER_DIR")).read_failures(categoria)
    if not voci:
        print(f"Torre vuota ({categoria}). Nessun fallimento archiviato.")
        return
    voci.sort(key=lambda v: str(v.get("last_seen") or ""), reverse=True)
    print(f"\n── TORRE DI K2 — {categoria} — {len(voci)} voci ──")
    print(f"{'ultimo':<20} {'n':>4}  {'categoria':<18} {'motivo':<14} {'da':<10} slug")
    for v in voci:
        d = v.get("detail") or {}
        print(f"{str(v.get('last_seen',''))[:19]:<20} "
              f"{v.get('count', 1):>4}  "
              f"{str(v.get('category','?')):<18} "
              f"{str(v.get('reason',''))[:14]:<14} "
              f"{str(d.get('raised_by') or '—')[:10]:<10} "
              f"{v.get('slug','?')}")
        if pieno:
            for k in sorted(d):
                print(f"      {k}: {d[k]}")
    # The reading of the reasons, next to the numbers: that is where it is needed, not in a doc.
    print("\n  empty_input/no_activity/no_substance -> il cerchio non aveva "
          "materia; se RICORRENTE punta a monte (lo scheduler)."
          "\n  empty_turn                           -> una figura non ha detto "
          "niente; punta al modello o al provider."
          "\n  crash/no_verdict                     -> punta a un bug.")


def cmd_hermit(args):
    """Feed external research into a box's Elder memory via the Hermit channel.
    Usage:
      python circle_king.py hermit research.md --reunion kingdom --name channel --domain business

    The work runs INSIDE the Dragon (`_run_hermit`, order `hermit`): the Dragon
    checks the box's `hermit_allowed` and writes into THAT box's memory.
    DA_FARE 199 (11/10): this command used to run `hermit.cmd_hermit` here, in
    the CLI process, which always opened ELDER_WISDOM_DB — the global memory —
    whatever `--reunion` said, skipped `hermit_allowed`, and wrote while the
    daemon was live. Checked here before sending, at zero cost: the file
    exists, it fits HERMIT_CORPUS_MAX_CHARS, and the box exists (an unknown
    box would land in the global memory without a word: `_get_memory_box`
    falls back to it). `--queue` is refused: no Muse reads that queue, only
    the HermitScout, which is off with the other Scouts (DA_FARE 88).
    """
    import argparse
    import asyncio
    parser = argparse.ArgumentParser(prog="circle_king.py hermit", add_help=False)
    parser.add_argument("file")
    parser.add_argument("--name",    "-n", default="hermit")
    parser.add_argument("--domain",  "-d", default="cross_domain")
    parser.add_argument("--reunion", "-r", default="default")
    parser.add_argument("--queue",   "-q", action="store_true")
    try:
        opts, _ = parser.parse_known_args(args)
    except SystemExit:
        print("Usage: python circle_king.py hermit FILE.md --reunion BOX [--name x] [--domain x]")
        return
    if opts.queue:
        print("❌ --queue non c'è più: la Musa la coda dell'Eremita non la legge; la legge solo "
              "lo Scout dell'Eremita, spento con gli altri Scout (DA_FARE 88).")
        print("   Senza --queue l'ordine va al Drago, che lo processa subito nella box indicata.")
        return
    _load_dotenv()
    path = os.path.abspath(opts.file)
    if not os.path.isfile(path):
        print(f"❌ File non trovato: {path}")
        return
    from hermit import CORPUS_MAX_CHARS
    n = len(open(path, encoding="utf-8").read())
    if n > CORPUS_MAX_CHARS:
        print(f"❌ {n} caratteri, oltre HERMIT_CORPUS_MAX_CHARS ({CORPUS_MAX_CHARS}): accorcia il file.")
        return

    async def _box_esiste():
        from circle_monk import CircleMonk
        reunions = await CircleMonk(_monk_db()).list_reunions(active_only=False)
        return any(r.get("reunion_id") == opts.reunion for r in reunions)
    if not asyncio.run(_box_esiste()):
        print(f"❌ La box '{opts.reunion}' non esiste: 'box list' mostra quelle vere.")
        return
    _write({"type": "hermit", "file": path, "name": opts.name, "domain": opts.domain,
            "circle_context": opts.reunion, "origin": "king"})
    print(f"🧙 Il Drago lo processa in sottofondo nella box [{opts.reunion}], {n} caratteri.")
    print("   Esito nella posta (hermit_complete / hermit_refused) e nel log [HERMIT];")
    print(f"   i pattern portano l'etichetta eremita:{opts.name}.")


def cmd_main(args):
    """Run a Main Circle session (Oracle→Elder→Kid→Oracle).
    Usage:
      python circle_king.py main "your question or topic"
      python circle_king.py main "topic" --context research --spins 2
      python circle_king.py main "topic" --manifest k2   # shows the k2 manifest at
                                                          # closing (default: OFF —
                                                          # the Main inherits no
                                                          # environment default, and a box
                                                          # without the target in its
                                                          # box_targets downgrades it
                                                          # to nothing anyway)
      python circle_king.py main "topic" --narrate       # the Consul's final narration,
                                                          # saved in the transcript
                                                          # (default: off — it used to be
                                                          # on via env and nobody
                                                          # read the text produced)
      python circle_king.py main "topic" --pre-research  # one web search BEFORE the
                                                          # opening, read by the Oracle and
                                                          # by the Elder: for a question
                                                          # of facts (default: off — the
                                                          # Oracle opens on the subject
                                                          # alone; it spends a search)
    """
    cmd = _k2.KINGDOM.by_name("main")
    try:
        order = cmd.build(args, trust_paths=True)
    except Exception as e:
        print(f"❌ {e}"); return
    if order is None:
        print(f'Usage: python circle_king.py {cmd.usage}')
        return
    if "manifest_ref" in order:
        shown = order["manifest_ref"] or "(none — dispatch power off this run)"
        print(f"📜 Manifest: {shown}")
    if order.get("pre_research"):
        print("🔎 Pre-research: on (one web search before the opening)")
    if order.get("consul_narration"):
        print("📝 Narrazione del Consul: on (una chiamata LLM in piu', salvata nel transcript)")
    _write(order)


def cmd_kid(args):
    """Trigger a Kid Circle (Kid→Elder→Oracle) — reactive auto-healing or manual.
    Usage:
      python circle_king.py kid "describe the problem"
      python circle_king.py kid "problem" --context kingdom
      python circle_king.py kid "problem" --no-manifest   # no command manifest this run (the default)
      python circle_king.py kid "problem" --manifest k2   # show a specific manifest (a key of COMMAND_SETS)
      python circle_king.py kid "problem" --scout         # force Scout on (default: on, see KID_SCOUT_ENABLED)
      python circle_king.py kid "problem" --no-scout      # force Scout off explicitly
    """
    cmd = _k2.KINGDOM.by_name("kid")
    order = cmd.build(args, trust_paths=True)
    if order is None:
        print(f'Usage: python circle_king.py {cmd.usage}')
        return
    if "scout_enabled" in order:
        print(f"🔭 Scout: {'on' if order['scout_enabled'] else 'off'}")
    _write(order)


def cmd_training(args):
    """Run a Training Circle (Elder→Kid→Oracle) — Elder opens with knowledge assessment.
    High Muse priority. Best for domain research and Hermit-linked analysis.
    Usage:
      python circle_king.py training "subject"
      python circle_king.py training "subject" --context business
      python circle_king.py training "subject" --data research.json
          # pre-supplied research (already compressed) — Elder opens from THIS
          # instead of firing a live Ranger search. --data content lands in
          # Circle.run_training_circle(research=...).
    """
    cmd = _k2.KINGDOM.by_name("training")
    try:
        order = cmd.build(args, trust_paths=True)
    except Exception as e:
        print(f"❌ {e}"); return
    if order is None:
        print(f'Usage: python circle_king.py {cmd.usage}')
        return
    if order.get("content"):
        print(f"📎 Pre-supplied research attached — Ranger auto-fetch will be skipped")
    _write(order)


def cmd_elder(args):
    """Elder Circle (ex "Analysis Circle"): Elder→Kid→Oracle. The Elder goes first and the Kid
    attacks the ELDER (not a position of the Oracle, as in the Main): a different angle
    of attack, a different job. It applies with or without attached data — the
    big payload is a capability, not the purpose, and `--data` is optional.
    Usage:
      python circle_king.py elder "subject"
      python circle_king.py elder --kingdom             # auto-load the kingdom box data
      python circle_king.py elder "subject" --context business --data file.txt
      python circle_king.py elder "subject" --no-manifest   # pure strategy, no command manifest (the default)
      python circle_king.py elder "subject" --manifest k2   # show a specific manifest (a key of COMMAND_SETS)
    """
    cmd = _k2.KINGDOM.by_name("elder")
    try:
        order = cmd.build(args, trust_paths=True)
    except Exception as e:
        print(f"❌ {e}"); return
    if order is None:
        print(f'Usage: python circle_king.py {cmd.usage}')
        return
    if order.get("include_kingdom_data"):
        print(f"📊 Kingdom analysis — Dragon will load live alchemist + monk data.")
    if order.get("content"):
        print(f"📎 Data attached ({len(order['content'])//1024+1} KB)")
    if "manifest_ref" in order:
        shown = order["manifest_ref"] or "(none — dispatch power off this run)"
        print(f"📜 Manifest: {shown}")
    _write(order)
    print(f"   Elder Circle → {order.get('circle_context')}")


def cmd_super(args):
    """Super Circle: Elder Circle + Kid Circle (6 turns of the three figures).
    The verdict of Phase 1 becomes the INPUT that the Kid criticizes at the opening
    of Phase 2 — no longer a position of the Oracle to defend: the Oracle
    never speaks twice in a row. Premium product.
    Usage:
      python circle_king.py super "subject"
      python circle_king.py super "subject" --context research --data brief.txt
      python circle_king.py super "subject" --no-scout   # turns off the external research
                                                          # in Phase 2 (default: ON —
                                                          # it is the only one of the 6 turns where it
                                                          # can still come in; Phase 1
                                                          # is always off, it has the payload)
    """
    cmd = _k2.KINGDOM.by_name("super")
    try:
        order = cmd.build(args, trust_paths=True)
    except Exception as e:
        print(f"❌ {e}"); return
    if order is None:
        print(f'Usage: python circle_king.py {cmd.usage}')
        return
    if order.get("content"):
        print(f"📎 Data attached")
    if "scout_enabled" in order:
        print(f"🔭 Scout (Fase 2): {'on' if order['scout_enabled'] else 'off'}")
    _write(order)
    print(f"   Super Circle (6 turni: E→K→O + K→E→O) → {order.get('circle_context')}")
    print("   ⏱  ~2-3× longer than a standard Main Circle.")



def cmd_temple(args):
    """The Temple — collects, indexes and selects the files of a project for
    any musebox (temple.py, always deterministic, never an
    LLM call), then 'ask' starts the Elder Circle on the selected files.
    Usage:
      python circle_king.py temple sync <project> <source_folder> [--box name] [--max-kb N]
      python circle_king.py temple list <project> [--box name]
      python circle_king.py temple select <project> "request" [--box name] [--top-n N]
      python circle_king.py temple ask <project> "request" [--box name] [--top-n N] [--max-chars N]

    --box defaults to 'code' (the only one in use today) — use it to reuse the
    Temple on a different musebox (e.g. 'kingdom_code'), without having to
    duplicate any of these commands.

    sync/list/select are CLI-only (they read/show local files, like
    hermit) — they do not go through the King's mailbox, no LLM cost. Only
    'ask' queues a session (Elder Circle on the chosen box,
    manifest always off — hard-wired, no flag to change it here, for
    any box).
    """
    if not args:
        print("Usage: python circle_king.py temple [sync|list|select|ask] ...")
        return
    action = args[0]

    if action in ("sync", "list", "select"):
        try:
            import temple
        except ImportError as e:
            print(f"❌ temple.py not found: {e}"); return
        old_argv = sys.argv
        try:
            sys.argv = ["temple.py", *args]
            temple._cli()
        except Exception as e:
            print(f"❌ {e}")
        finally:
            sys.argv = old_argv
        return

    if action == "ask":
        cmd = _k2.KINGDOM.by_name("temple ask")
        try:
            order = cmd.build(args[1:], trust_paths=True)
        except Exception as e:
            print(f"❌ {e}"); return
        if order is None:
            print(f'Usage: python circle_king.py {cmd.usage}')
            return
        box_used = order.get("circle_context", "?")
        print(f"📜 Manifest: (nessuno — cablato off per la box '{box_used}')")
        print(f"📎 Content pacchettizzato da Il Tempio (~{len(order['content'])//1024+1} KB)")
        _write(order)
        print(f"   Elder Circle → {box_used}")
        return

    print(f"Unknown temple subcommand: {action}")
    print("Use: sync | list | select | ask")


def cmd_box(args):
    """Manage memory boxes — each circle_context can have its own isolated Elder memory.
    Usage:
      python circle_king.py box list                           # all registered contexts + box paths
      python circle_king.py box create "project_x" \
            --db elder/project_x.db --label "My Project X"    # new box for a project
      python circle_king.py box create "code" --shared-db \
            --domains code_patterns,cross_domain --label "Code review"
            # --shared-db: uses elder/elder_wisdom.db instead of a dedicated
            # file, scoped only by --domains. Needed for any box that wants
            # Training Circle -> Muse -> memory to actually land, since Muse
            # today writes only to the global memory instance (see
            # circle_dragon.py _run_muse). Use a dedicated --db instead only
            # for boxes that opt out of Muse entirely via --no-compress.
      python circle_king.py box create "client_acme" --no-compress
            # Muse never mines this box's sessions into shared memory —
            # for a client's own private data. Transcripts still get saved
            # to disk (data2/museboxes/client_acme/sessions/), just never
            # read by the global Muse batch. Use --compress to turn back on.
      python circle_king.py box create "kingdom" --scout
            # Pin kid_circle's Scout (on-demand web research) ON by default
            # for THIS box — every kid order dispatched here runs with scout
            # unless the single order says otherwise. --no-scout pins it OFF;
            # --scout-inherit resets a pinned box back to following the
            # global env default (KID_SCOUT_ENABLED). Omit all three and an
            # existing box's policy is left exactly as it is. Only
            # kid_circle reads this: main is always-on, training/elder
            # always-off, both hardcoded by design.
      python circle_king.py box create "kingdom" --grade premium
            # Pin this box's kid/elder/oracle sessions to a grade regardless
            # of the whole-Circle premium/standard switch (apply_grade /
            # K2_GRADE / a "set_grade" order) — for automations that must
            # run at a fixed grade concurrently with boxes on the global one.
            # --grade standard pins the other way; --grade follow clears a
            # pin back to following the global grade. Omit the flag and an
            # existing box's pin is left exactly as it is. An unsatisfiable
            # pin (no model registered for that grade) fails open per-call
            # with a warning — it never breaks a session.
      python circle_king.py box create "outpost" --targets outpost --no-compress
            # --targets: the targets the CUSTOM CIRCLES of this box
            # may command (keys of COMMAND_SETS in kingdom_manifest.py, and the
            # links declared in CIRCLE_LINKS).
            # It is a CAP, not a routing: who commands and whom is
            # declared by the circle's method; this list LIMITS it. A new
            # box is born with no targets, and the five default circles never
            # dispatch anyway. --no-targets removes them all.
      python circle_king.py box info kingdom                   # stats for one box
      python circle_king.py box export kingdom backup.json     # portable JSON export
      python circle_king.py box import backup.json --box restored_kingdom
      python circle_king.py box prompt show kingdom             # view this box's custom prompts
      python circle_king.py box prompt set kingdom elder_open extra.md
                                                                  # ADD extra system text for a role
                                                                  # in this box (never replaces the
                                                                  # role's base prompt_*.md)
      python circle_king.py box prompt clear kingdom elder_open   # remove one role's override
      python circle_king.py box prompt clear kingdom                 # remove ALL overrides for this box
    """
    if not args:
        print("Usage: python circle_king.py box [list|create|info|files|prompt|export|import] ...")
        return

    subcmd = args[0].lower()

    # Per-box configurable roles (box_prompts / box_files) and WHEN each one
    # fires. ONE list only, defined before the branches, so that 'files' and
    # 'prompt' validate against the same truth (before, it lived inside the
    # 'files' branch and 'box prompt set' did not validate at all: a typo in the role
    # became a sent order that never fired — the same typo-proofing
    # class already closed for files).
    # 'consul' fires ONLY in the post-session narration: the other four
    # Consul call sites (Scout relay, Oracle brief, rerank, Muse
    # compression) are mechanical with format contracts and do not read the box
    # config — see _consul_narrate in circle.py.
    # oracle_council/oracle_analysis RETIRED as registered roles (and so
    # as valid box_prompts/box_files keys): both closings are now
    # oracle_close + a circle_addition loaded from the circle's own
    # method (k1_tower: prompt_oracle_tower.md) — NEVER from box_prompts. See
    # decisions doc §3. 23/08: the example cited was the reflection, which left the
    # catalog; the "tower, when it exists" has existed since 07/08.
    # kid deliberately stays a single key, not per-formation: its
    # customization is done in the circle, not in the role — see doc §2.
    # The table of the roles NO LONGER lives here: it was a copy inside a CLI
    # command, and the validator of the PRO circles needs the same
    # knowledge. Now it is in circle.py next to _HEADER, where the roles are
    # defined, and both read it — one fact, one place. (In the move the
    # descriptions were also corrected: none of the three that touch the
    # Super Circle named it.)
    # Local import like every other one in here: it must not weigh on the startup
    # of the CLI for the commands that are not about boxes.
    from circle import ROLE_WHEN as _ROLE_WHEN

    if subcmd == "list":
        import asyncio, sys
        from pathlib import Path
        _load_dotenv()
        db = _monk_db()
        if not Path(db).exists():
            print(f"(monk DB not found at {db} — Kingdom not yet started)")
            return
        async def _list():
            from circle_monk import CircleMonk
            monk = CircleMonk(db)
            reunions = await monk.list_reunions(active_only=False)
            print(f"{'CONTEXT':<20} {'BOX / DB PATH':<40} {'SESSIONS':<10} {'COST'}")
            print("-" * 84)
            for r in reunions:
                box  = r.get("memory_db_path") or "(global)"
                size = ""
                p    = Path(r.get("memory_db_path",""))
                if p.exists():
                    size = f" [{p.stat().st_size//1024}KB]"
                print(f"  {r['reunion_id']:<18} {box+size:<40} {r['total_sessions']:<10} ${r['total_cost_usd']:.4f}")
        asyncio.run(_list())
        return

    if subcmd == "create":
        if len(args) < 2:
            print("Usage: python circle_king.py box create NAME [--db path | --shared-db] "
                  "[--label text] [--profile p] [--domains d1,d2,...] "
                  "[--no-compress | --compress] "
                  "[--scout | --no-scout | --scout-inherit] "
                  "[--grade premium|standard|follow] "
                  "[--targets outpost,k2 | --no-targets]")
            print("Su una box GIA' registrata aggiorna SOLO i campi passati: "
                  "profilo, label, db, k1, budget e hermit non vengono mai "
                  "toccati se non richiesti esplicitamente.")
            return
        name = args[1]
        # None = flag not passed. On a NEW box the usual defaults are filled in
        # further below; on an EXISTING box a field not passed does NOT enter
        # the order and stays as it is (preserve-on-update, as for domains/
        # prompt/compress/scout/grade). Before, 'box create kingdom --grade
        # premium' silently downgraded the council to client_general and
        # zeroed the permissions — reproduced, closed here.
        db_path = None; db_given = False
        label = None; profile = None
        compress_allowed = None  # None = don't touch this flag at all if box already exists
        memory_domains   = None  # None = don't touch existing domains either
        kid_scout        = None  # None = don't touch; -1 inherit env / 0 off / 1 on
        grade_pin        = None  # None = don't touch; '' follow-global / 'premium' / 'standard'
        box_targets      = None  # None = don't touch; '' no target; 'k1,k2' csv
        i = 2
        while i < len(args):
            if args[i] == "--db"    and i+1 < len(args): db_path  = args[i+1]; db_given = True; i += 2
            elif args[i] == "--shared-db":
                # Point this box at the shared/global elder_wisdom.db instead
                # of a dedicated file — use --domains to scope it logically
                # instead of physically isolating it.
                #
                # CORRECTED NOTE (28/07). It used to say here that the Muse writes
                # ONLY to the global memory and never to a box's dedicated DB,
                # and that --shared-db was therefore needed to make
                # Training Circle -> Muse -> memory land. That is FALSE since the
                # Muse became box-aware: MUSE_BOX_AWARE is 1 by default in
                # circle_dragon.py and is also 1 in _env.k2, and
                # _run_muse_for_box binds the Muse Queen to the box's memory
                # (_get_memory_box) before applying the patterns. A box with its
                # own --db closes its learning cycle inside its own
                # DB.
                # So today the choice is only between SHARED memory (the
                # patterns of this box are seen by all the boxes on the global DB)
                # and ISOLATED memory (--db): there is no longer a function that is
                # lost by choosing the second.
                db_path = ""; db_given = True; i += 1
            elif args[i] == "--label" and i+1 < len(args): label  = args[i+1]; i += 2
            elif args[i] == "--profile" and i+1 < len(args): profile = args[i+1]; i += 2
            elif args[i] == "--domains" and i+1 < len(args):
                # .lower() like --targets (which lowercases) and NOT like
                # --profile (which does not): the two precedents the comment
                # cited together behave differently, and here the tolerance
                # of --targets is needed. The enum values are all
                # lowercase, so '--domains Business' is a typing
                # typo, not a different request. (Finding 2 of the audit.)
                memory_domains = [d.strip().lower()
                                  for d in args[i+1].split(",") if d.strip()]
                # EMPTY LIST: refused, and it is not pedantry. '--domains ""'
                # does not register "no domain": it registers [] , and [] downstream
                # did NOT isolate the box on the common floor — it left it WITHOUT
                # RESTRICTIONS, that is the opposite of what whoever writes it
                # believes. Same class of failure as the unknown value here
                # below, case "no value". (Finding 1 of the audit.)
                if not memory_domains:
                    print(f"❌ --domains non contiene nessun dominio ({args[i+1]!r}). "
                          f"Ometti il flag per NON toccare i domini della box; "
                          f"scrivi --domains cross_domain per limitarla al solo "
                          f"pavimento comune. Nessun ordine inviato.")
                    return
                # Validated HERE against the Domain enum, in the same typo-proofing
                # class as --targets (against COMMAND_SETS) and --profile
                # (against ALL_PROFILES). Before, NOBODY validated it, neither
                # here nor in the Monk: a misspelled domain entered the
                # registry and never failed — _infer_domain compares
                # the inferred one with this list, so a nonexistent item
                # simply matches nothing and the box slides onto
                # cross_domain forever, silently. It is the door everything goes
                # through every time a new domain is added: without a
                # gate, a typo is discovered months later as "this box does not
                # remember anything".
                from elder_memory import Domain as _Dom
                _vivi = {d.value for d in _Dom}
                _ignoti = [d for d in memory_domains if d not in _vivi]
                if _ignoti:
                    print(f"❌ Dominio di memoria sconosciuto: {', '.join(_ignoti)}. "
                          f"Dichiarati in elder_memory.Domain: {', '.join(sorted(_vivi))}. "
                          f"Nessun ordine inviato.")
                    return
                i += 2
            elif args[i] == "--no-compress": compress_allowed = False; i += 1
            elif args[i] == "--compress":    compress_allowed = True;  i += 1
            elif args[i] == "--scout":         kid_scout =  1; i += 1
            elif args[i] == "--no-scout":      kid_scout =  0; i += 1
            elif args[i] == "--scout-inherit": kid_scout = -1; i += 1
            elif args[i] == "--targets" and i+1 < len(args):
                # Validated HERE against COMMAND_SETS, like --profile and not like
                # --grade (which warns and goes on): a misspelled target
                # is not a wrong default, it is a PERMISSION that will never
                # fire — the custom circle would close without a
                # dispatch and the diagnosis would start from the wrong place.
                # 20/12 (dafare 273): the known targets are the kingdoms plus the links
                # declared in CIRCLE_LINKS (circle_links.py), read from K2's own env.
                import circle_links
                _known = set(circle_links.known_targets())
                _asked = [t.strip().lower() for t in args[i+1].split(",") if t.strip()]
                _unknown = [t for t in _asked if t not in _known]
                if _unknown:
                    print(f"❌ Bersaglio sconosciuto: {', '.join(_unknown)}. "
                          f"Dichiarati in COMMAND_SETS: {', '.join(sorted(_known))}. "
                          f"Nessun ordine inviato.")
                    return
                box_targets = ",".join(dict.fromkeys(_asked))
                i += 2
            elif args[i] == "--no-targets":
                box_targets = ""; i += 1
            elif args[i] == "--grade" and i+1 < len(args):
                gval = args[i+1].strip().lower()
                if gval in ("premium", "standard"):
                    grade_pin = gval
                elif gval in ("follow", "inherit", "none", ""):
                    grade_pin = ""
                else:
                    print(f"⚠️  --grade must be 'premium', 'standard' or 'follow' "
                          f"— got {args[i+1]!r}, ignored (pin left untouched)")
                i += 2
            else: i += 1
        # --profile: validated HERE, like --grade (which, however, warns and ignores).
        # Here it is REFUSED: on a NEW box "ignore" would silently create a
        # client_general; on an existing one the typo would emerge only in the
        # Dragon's async log (the Monk's ValueError) after an "ordine
        # inviato". Same typo-proofing class as the validation of the roles.
        # (Finding B of the external check.)
        if profile is not None:
            from circle_monk import ALL_PROFILES
            if profile not in ALL_PROFILES:
                print(f"Profilo sconosciuto: '{profile}'. "
                      f"Ammessi: {', '.join(sorted(ALL_PROFILES))}")
                return

        # Does the box already exist? Same anti-false-success check as
        # 'box prompt set': get_reunion() falls back SILENTLY to 'default',
        # so without the comparison on the id a new box would look
        # existing (and conversely 'default' itself is seeded, therefore
        # existing in its own right).
        import asyncio
        _load_dotenv()
        _db = _monk_db()
        async def _already():
            from circle_monk import CircleMonk
            monk    = CircleMonk(_db)
            reunion = await monk.get_reunion(name)
            return bool(reunion) and reunion.get("reunion_id") == name
        try:
            box_exists = asyncio.run(_already())
        except Exception as e:
            # Unreadable registry: NO order. Treating the box as
            # existing seemed fail-closed, but here the registry itself does not
            # answer — not "box not registered" (that case, after the fix of
            # get_memory_db_path in circle_monk.py, isolates on a file
            # of its own anyway instead of sharing the global DB; the divergence that
            # motivated this bail-out in that form is gone. But if
            # the DB is unreachable we know NOTHING — neither whether the box
            # exists, nor which profile/policy it would have. The only outcome without
            # surprises remains doing nothing and saying so.
            print(f"❌ Registro non leggibile ({e}): nessun ordine inviato. "
                  f"Riprova quando il registro risponde.")
            return

        if box_exists:
            # 'box create' on an existing box with NO field still produced
            # an almost-empty order that ended up in the queue and was
            # processed for nothing. (Finding D of the external check.)
            # Nothing to update -> no order: same rule as the
            # clear of an unconfigured role.
            if (label is None and profile is None and not db_given
                    and memory_domains is None and compress_allowed is None
                    and kid_scout is None and grade_pin is None
                    and box_targets is None):
                print(f"ℹ️  Box '{name}' gia' registrata e nessun campo "
                      f"passato: niente da aggiornare, nessun ordine "
                      f"inviato. Stato: python circle_king.py box info {name}")
                return
            order = {"type": "register_box", "reunion_id": name}
            if label   is not None: order["label"]          = label
            if profile is not None: order["profile"]        = profile
            if db_given:            order["memory_db_path"] = db_path
            print(f"ℹ️  Box '{name}' gia' registrata: aggiorno SOLO i campi "
                  f"passati. Profilo, label, db, bersagli, budget e "
                  f"hermit restano invariati se non richiesti.")
        else:
            # NEW box: the usual defaults, identical to before the fix.
            if profile is None: profile = "client_general"
            if label   is None: label   = name
            if not db_given:    db_path = f"elder/{name}.db"
            order = {"type": "register_box",
                     "reunion_id": name, "label": label,
                     "memory_db_path": db_path, "profile": profile}
        if compress_allowed is not None:
            # Only include the key when the user actually asked for it — its
            # absence tells the Dragon "leave whatever this box already has
            # alone" (new boxes default to compress-on either way). This
            # avoids a plain 'box create NAME --label x' silently resetting
            # an existing private box back to compress-on.
            order["muse_compress_allowed"] = compress_allowed
        if memory_domains is not None:
            # Same "only if explicitly asked" rule as muse_compress_allowed —
            # absence means "leave whatever domains this box already has
            # alone" (new boxes still default to ["cross_domain"]).
            order["memory_domains"] = memory_domains
        if kid_scout is not None:
            # Same "only if explicitly asked" rule again: a routine
            # 'box create NAME --label x' on an existing box must never
            # silently reset its pinned scout policy. New boxes default to
            # -1 (inherit the env) either way.
            order["kid_scout_enabled"] = kid_scout
        if grade_pin is not None:
            # Same "only if explicitly asked" rule again: a routine
            # 'box create NAME --label x' on an existing box must never
            # silently clear its pinned grade. New boxes default to '' (no
            # pin, follow the global grade) either way.
            order["grade_pin"] = grade_pin
        if box_targets is not None:
            # Same "only if asked" rule as all the others: a
            # 'box create NAME --label x' on an existing box must never
            # silently remove its targets. A NEW box is born without any anyway
            # (DEFAULT '' of the column), which is the right direction for a
            # permission — unlike muse_compress_allowed, which is born
            # ON.
            order["box_targets"] = box_targets
        _write(order)
        if db_path is None:
            box_note = "(db invariato)"
        else:
            box_note = db_path or "(shared — elder/elder_wisdom.db)"
        print(f"✅ Box create order sent: [{name}] -> {box_note}")
        if box_targets is not None:
            print(f"   🎯 Bersagli comandabili: "
                  f"{box_targets or '(nessuno — questa box non dispaccia)'}")
        if compress_allowed is False:
            print(f"   🔒 Muse compression OFF — sessions stay private to this box, never mined into shared memory.")
        elif compress_allowed is True:
            print(f"   🔓 Muse compression ON.")
        if memory_domains is not None:
            print(f"   🗂  Memory domains: {', '.join(memory_domains)}")
        if kid_scout == 1:
            print(f"   🔭 Kid scout pinned ON for this box (per-order override still wins).")
        elif kid_scout == 0:
            print(f"   🔭 Kid scout pinned OFF for this box (per-order override still wins).")
        elif kid_scout == -1:
            print(f"   🔭 Kid scout back to inherit — follows the global KID_SCOUT_ENABLED env.")
        if grade_pin == "premium":
            print(f"   ⚙️  Grade PINNED to premium for this box's sessions (bypasses the global grade).")
        elif grade_pin == "standard":
            print(f"   ⚙️  Grade PINNED to standard for this box's sessions (bypasses the global grade).")
        elif grade_pin == "":
            print(f"   ⚙️  Grade pin cleared — this box now follows the global grade again.")
        print(f"   Dragon will register it on next cycle.")
        return

    if subcmd == "info":
        if len(args) < 2:
            print("Usage: python circle_king.py box info CONTEXT_NAME")
            return
        import asyncio
        ctx = args[1]
        _load_dotenv()
        db  = _monk_db()
        async def _info():
            from circle_monk import CircleMonk
            monk     = CircleMonk(db)
            report   = await monk.reunion_report(ctx)
            print(report)
            box_path = await monk.get_memory_db_path(ctx)
            if not box_path:
                box_path = circle_path("ELDER_WISDOM_DB")
            from pathlib import Path
            p = Path(box_path)
            if not p.exists():
                print(f"  Memory box:  {box_path} (not yet created)")
                return
            print(f"\n  Memory box:  {box_path} ({p.stat().st_size // 1024} KB)")
            try:
                from elder_memory import WisdomMemory
                mem    = WisdomMemory(box_path)
                report = mem.health_report_sync()
                mem.close()
                by_status = report.get("by_status", {})
                print(f"  Active patterns: {report['active_patterns']}  (CORE: {report['core_count']})")
                for status, stats in sorted(by_status.items()):
                    if status == "DEPRECATED":
                        continue
                    print(f"    {status:<12} {stats['count']:>4} patterns  avg conf: {stats['avg_confidence']:.3f}")
            except Exception as e:
                import sqlite3
                try:
                    conn = sqlite3.connect(box_path)
                    row  = conn.execute("""
                        SELECT COUNT(*) n,
                               ROUND(AVG(confidence_score), 3) avg_c,
                               SUM(CASE WHEN epistemic_status='CORE' THEN 1 ELSE 0 END) core_cnt
                        FROM wisdom_patterns
                        WHERE epistemic_status != 'DEPRECATED'
                    """).fetchone()
                    conn.close()
                    if row and row[0]:
                        print(f"  Active patterns: {row[0]}  (CORE: {row[2]})  avg confidence: {row[1]:.3f}")
                    else:
                        print("  Memory box is empty")
                except Exception as sql_err:
                    print(f"  Memory stats unavailable: {sql_err}")
        asyncio.run(_info())
        return

    if subcmd == "export":
        if len(args) < 3:
            print("Usage: python circle_king.py box export CONTEXT_NAME output.json")
            return
        import asyncio, json as _json
        ctx, outfile = args[1], args[2]
        _load_dotenv()
        db = _monk_db()
        async def _export():
            from circle_monk import CircleMonk
            monk     = CircleMonk(db)
            box_path = await monk.get_memory_db_path(ctx)
            if not box_path:
                box_path = circle_path("ELDER_WISDOM_DB")
            import sqlite3; from pathlib import Path
            if not Path(box_path).exists():
                print(f"❌ Box DB not found: {box_path}"); return
            conn   = sqlite3.connect(box_path)
            conn.row_factory = sqlite3.Row
            rows   = conn.execute("""
                SELECT id, pattern_text, domain_tag, epistemic_status,
                       confidence_score, confirmation_count, certified_for_ai,
                       supersedes_id, source_session_id, created_at, last_validated_at
                FROM wisdom_patterns
                WHERE epistemic_status != 'DEPRECATED'
                ORDER BY epistemic_status, confidence_score DESC
            """).fetchall()
            export = {"box": ctx, "db_path": box_path, "count": len(rows),
                      "exported_at": __import__("datetime").datetime.utcnow().isoformat(),
                      "patterns": [dict(r) for r in rows]}
            conn.close()
            Path(outfile).write_text(_json.dumps(export, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"✅ Exported {len(rows)} patterns from [{ctx}] -> {outfile}")
        asyncio.run(_export())
        return

    if subcmd == "files":
        # REFERENCE files per role (reunions.box_files) — twin of
        # 'box prompt', same road: read-only reading here, writing
        # ALWAYS via an order in the Royal Mail (the Dragon is the only owner
        # of the DB). box_prompts carries instructions and goes in the system; box_files
        # carries DATA and goes in the user message, fenced.
        #
        #   box files show      CONTEXT
        #   box files available CONTEXT
        #   box files add       CONTEXT ROLE file.md [other.md ...]
        #   box files remove    CONTEXT ROLE file.md
        #   box files set       CONTEXT ROLE file.md [other.md ...]
        #   box files clear     CONTEXT [ROLE]
        # _ROLE_WHEN is defined ONCE at the start of cmd_box, before the branches:
        # shared with 'box prompt', same list and same validation.
        import asyncio, os, re
        from pathlib import Path as _P

        def _box_dir(ctx):
            """data2/museboxes/<box>/files/ — the same folder that
            'temple sync' populates. Name sanitized as in circle.py."""
            n = re.sub(r"[^A-Za-z0-9_-]", "_", (ctx or "").strip())
            n = (n.strip("._") or "default")[:80]
            return _P(circle_path("TEMPLE_ROOT")) / n / "files"

        def _available(ctx):
            d = _box_dir(ctx)
            if not d.is_dir():
                return None
            return sorted(f.relative_to(d).as_posix()
                          for f in d.rglob("*")
                          if f.is_file() and not f.is_symlink() and f.name != "_index.json")

        def _current(ctx):
            """(exists, box_files). get_reunion() falls back SILENTLY to
            'default' for an unregistered box: without the check
            on the id the configuration of ANOTHER box would be read as
            a base, "Ordine inviato" would be printed as a success, and the Dragon
            would discard the order with a warning that nobody at the terminal
            sees. Adversarial review finding, accepted."""
            _load_dotenv()
            db = _monk_db()
            async def _lookup():
                from circle_monk import CircleMonk
                monk    = CircleMonk(db)
                reunion = await monk.get_reunion(ctx)
                if not reunion or reunion.get("reunion_id") != ctx:
                    return (False, {})
                return (True, dict(reunion.get("box_files", {})))
            return asyncio.run(_lookup())

        def _usage():
            print("Usage:")
            print("  python circle_king.py box files show      CONTEXT")
            print("  python circle_king.py box files available CONTEXT")
            print("  python circle_king.py box files add       CONTEXT ROLE file.md [...]")
            print("  python circle_king.py box files remove    CONTEXT ROLE file.md")
            print("  python circle_king.py box files set       CONTEXT ROLE file.md [...]")
            print("  python circle_king.py box files clear     CONTEXT [ROLE]")
            print()
            print("  I file stanno in data2/museboxes/CONTEXT/files/ (usa 'temple sync' per depositarli).")
            print("  Il RUOLO decide anche in quale cerchio i file compaiono:")
            for r, when in _ROLE_WHEN.items():
                print(f"    {r:<17} -> {when}")
            print()
            print("  Costo: i file di un ruolo entrano OGNI volta che quel ruolo parla.")
            print("  'kid' parla a ogni turno di critica, quindi si ripaga a ogni spin;")
            print("  i ruoli di apertura/chiusura una volta per sessione. Tetto per ruolo:")
            print("  BOX_FILES_MAX_CHARS (default 60000 caratteri, ~15k token).")

        if len(args) < 2:
            _usage(); return
        action = args[1].lower()

        if action == "show":
            if len(args) < 3:
                _usage(); return
            ctx = args[2]
            exists, cur = _current(ctx)
            if not exists:
                print(f"Box '{ctx}' non registrata. Elencale con: python circle_king.py box list")
                return
            if not cur:
                print(f"[{ctx}] non ha file di riferimento — ogni ruolo si comporta come prima.")
                return
            avail = _available(ctx)
            print(f"FILE DI RIFERIMENTO DI [{ctx}]  (cartella: {_box_dir(ctx)})")
            for role in sorted(cur):
                names = cur[role] if isinstance(cur[role], list) else [cur[role]]
                print(f"  {role:<17} -> {_ROLE_WHEN.get(role, 'RUOLO SCONOSCIUTO — non scattera mai')}")
                for n in names:
                    mark = ""
                    if avail is not None and n not in avail:
                        mark = "   [!] non presente nella cartella"
                    print(f"      - {n}{mark}")
            return

        if action == "available":
            if len(args) < 3:
                _usage(); return
            ctx = args[2]
            avail = _available(ctx)
            if avail is None:
                print(f"Cartella non trovata: {_box_dir(ctx)}")
                print("Depositali con: python circle_king.py temple sync <progetto> <cartella> --box " + ctx)
                return
            print(f"FILE DISPONIBILI in {_box_dir(ctx)}  ({len(avail)}):")
            for n in avail:
                print(f"  {n}")
            if not avail:
                print("  (nessuno)")
            return

        if action in ("add", "remove", "set"):
            if len(args) < 5:
                _usage(); return
            ctx, role, names = args[2], args[3], list(args[4:])
            if role not in _ROLE_WHEN:
                print(f"Ruolo sconosciuto: '{role}'. Ammessi: {', '.join(_ROLE_WHEN)}")
                return
            exists, cur = _current(ctx)
            if not exists:
                print(f"Box '{ctx}' non registrata. Elencale con: python circle_king.py box list")
                return
            avail = _available(ctx)
            if action in ("add", "set"):
                # Refuses a name that does not exist: a typo here would become
                # a '[not readable]' row inside the prompt at runtime,
                # silent and discovered late. It applies EVEN when the folder
                # does not exist yet: before, the check was skipped altogether
                # in that case (box created, 'temple sync' not yet
                # done — a perfectly normal scenario) and the typo got through.
                # Adversarial review finding, accepted.
                if avail is None:
                    print(f"Cartella non trovata: {_box_dir(ctx)}")
                    print("Deposita prima i file con: python circle_king.py temple sync "
                          f"<progetto> <cartella> --box {ctx}")
                    return
                missing = [n for n in names if n not in avail]
                if missing:
                    print(f"File non presenti in {_box_dir(ctx)}: {', '.join(missing)}")
                    print(f"Disponibili ({len(avail)}): {', '.join(avail) or '(nessuno)'}")
                    return
            have = cur.get(role) or []
            if isinstance(have, str):
                have = [have]
            if action == "set":
                new = names
            elif action == "add":
                new = have + [n for n in names if n not in have]
            else:
                new = [n for n in have if n not in names]
            # ROLE-SCOPED order: sends only the touched role and leaves the
            # merge to the Dragon, sole owner of the DB. Sending the whole
            # dictionary computed here opens a lost-update window between two
            # close commands on different roles — which is the normal flow
            # of configuring a box.
            # The order carries the OPERATION, not the list computed here:
            # two 'add' in a row on the SAME role, before the Dragon's round,
            # would lose the first if each one sent its own result,
            # computed on a read that does not see the order still in the queue.
            _write({"type": "set_box_files", "reunion_id": ctx,
                    "role": role, "op": action, "names": names})
            print(f"Ordine inviato: [{ctx}] ruolo '{role}' -> {new or '(nessun file)'}")
            print(f"   Scattera in: {_ROLE_WHEN[role]}")
            if role == "kid" and new:
                print("   NB: il Kid parla a OGNI turno di critica — questi file "
                      "si ripagano a ogni spin.")
            print("   Il Drago lo applica al prossimo giro.")
            return

        if action == "clear":
            if len(args) < 3:
                _usage(); return
            ctx = args[2]
            role = args[3] if len(args) > 3 else None
            exists, cur = _current(ctx)
            if not exists:
                print(f"Box '{ctx}' non registrata. Elencale con: python circle_king.py box list")
                return
            if role:
                if role not in cur:
                    print(f"[{ctx}] non ha file per il ruolo '{role}' — niente da togliere.")
                    return
                _write({"type": "set_box_files", "reunion_id": ctx,
                        "role": role, "op": "set", "names": []})
                print(f"Ordine inviato: [{ctx}] ruolo '{role}' azzerato.")
            else:
                _write({"type": "set_box_files", "reunion_id": ctx, "box_files": {}})
                print(f"Ordine inviato: [{ctx}] TUTTI i file di riferimento azzerati.")
            return

        _usage()
        return

    if subcmd == "prompt":
        # python circle_king.py box prompt show CONTEXT_NAME
        # python circle_king.py box prompt set CONTEXT_NAME ROLE file.md
        # python circle_king.py box prompt clear CONTEXT_NAME [ROLE]
        if len(args) < 2:
            print("Usage: python circle_king.py box prompt [show|set|clear] CONTEXT_NAME ...")
            print("  Roles: elder | kid | oracle_open | oracle_close |")
            print("         oracle_training | elder_training | elder_open | consul")
            return
        action = args[1].lower()

        if action == "show":
            if len(args) < 3:
                print("Usage: python circle_king.py box prompt show CONTEXT_NAME"); return
            ctx = args[2]
            import asyncio
            _load_dotenv()
            db = _monk_db()
            async def _show():
                from circle_monk import CircleMonk
                monk    = CircleMonk(db)
                reunion = await monk.get_reunion(ctx)
                prompts = (reunion or {}).get("box_prompts", {})
                if not prompts:
                    print(f"[{ctx}] has no custom prompts — every role uses its base prompt.")
                    return
                for role, text in prompts.items():
                    print(f"── {role} " + "─"*(60-len(role)))
                    print(text)
                    print()
            asyncio.run(_show())
            return

        if action == "set":
            if len(args) < 5:
                print("Usage: python circle_king.py box prompt set CONTEXT_NAME ROLE file.md")
                return
            ctx, role, fpath = args[2], args[3], args[4]
            # Same typo-proofing guarantee as 'box files add': a wrong
            # role here used to become "ordine inviato" for a prompt that would
            # NEVER have fired.
            if role not in _ROLE_WHEN:
                print(f"Ruolo sconosciuto: '{role}'. Ammessi: {', '.join(_ROLE_WHEN)}")
                return
            from pathlib import Path
            p = Path(fpath)
            if not p.exists():
                print(f"❌ File non trovato: {fpath}"); return
            text = p.read_text(encoding="utf-8").strip()
            if not text:
                print(f"❌ File vuoto: {fpath}. Per togliere un prompt usa "
                      f"'box prompt clear {ctx} {role}'.")
                return
            # Writing ALWAYS goes through the order in the Royal Mail (the Dragon is
            # the only owner of the DB). The read here only serves to
            # check that the box really exists: get_reunion() falls back
            # SILENTLY to 'default', so without the check on the id
            # "ordine inviato" would be printed for a box never registered.
            import asyncio
            _load_dotenv()
            db = _monk_db()
            async def _exists():
                from circle_monk import CircleMonk
                monk    = CircleMonk(db)
                reunion = await monk.get_reunion(ctx)
                return bool(reunion) and reunion.get("reunion_id") == ctx
            if not asyncio.run(_exists()):
                print(f"❌ Box '{ctx}' non registrata. Elencale con: "
                      f"python circle_king.py box list")
                return
            # ROLE-SCOPED ORDER: carries the operation and the text of THIS
            # role, not the whole dictionary. With the whole dictionary three
            # commands in a row on three different roles left only one,
            # because each one rewrote everything starting from a read that did not
            # see the orders still in the queue.
            _write({"type": "set_box_prompts", "reunion_id": ctx,
                    "role": role, "op": "set", "text": text})
            print(f"✅ Prompt order sent: [{ctx}] role '{role}' ({len(text)} char).")
            print(f"   Dragon will merge it in on next cycle — ADDED to the role's base prompt, never replacing it.")
            return

        if action == "clear":
            if len(args) < 3:
                print("Usage: python circle_king.py box prompt clear CONTEXT_NAME [ROLE]")
                return
            ctx  = args[2]
            role = args[3] if len(args) > 3 else None
            import asyncio
            _load_dotenv()
            db = _monk_db()
            async def _fetch():
                # As for 'set': the read checks that the box really
                # exists (get_reunion falls back SILENTLY to 'default') — and
                # here it also serves to read the current prompts for the check
                # below.
                from circle_monk import CircleMonk
                monk    = CircleMonk(db)
                reunion = await monk.get_reunion(ctx)
                if not reunion or reunion.get("reunion_id") != ctx:
                    return None
                return reunion
            reunion = asyncio.run(_fetch())
            if reunion is None:
                print(f"❌ Box '{ctx}' non registrata. Elencale con: "
                      f"python circle_king.py box list")
                return
            if role:
                # Mirror of 'box files clear': a role with no prompt
                # configured does NOT emit an empty order — a typo here
                # would make you believe you removed a prompt that actually stays.
                cur = reunion.get("box_prompts") or {}
                if role not in cur:
                    print(f"[{ctx}] non ha un prompt per il ruolo '{role}' — niente da togliere.")
                    return
                # role-scoped: does not touch the other roles
                _write({"type": "set_box_prompts", "reunion_id": ctx,
                        "role": role, "op": "clear"})
            else:
                # total reset: here the empty dictionary IS the operation
                _write({"type": "set_box_prompts", "reunion_id": ctx, "box_prompts": {}})
            scope = f"role '{role}'" if role else "ALL roles"
            print(f"✅ Clear order sent: [{ctx}] {scope}.")
            print(f"   Dragon will apply it on next cycle.")
            return

        print(f"Unknown 'box prompt' action: {action}")
        print("Use: show | set | clear")
        return

    print(f"Unknown box subcommand: {subcmd}")
    print("Use: list | create | info | files | prompt | export | import")

def cmd_link(args):
    """The programs K2 is linked to (CIRCLE_LINKS), and the allowance of their envelopes.

    A linked program leaves envelopes in its slot, and an envelope can open a paid circle. Two things
    always bound that: the circle's cooldown and the spending cap of each role the circle calls (kept
    in memory: it opens again after its window, a day by default, and at every restart; and it is
    shared with every other circle). The allowance is a third, and it is an OPTION: a link that was
    never armed has none.

    Usage:
      python circle_king.py link status              # every declared link: active or why not, and its allowance
      python circle_king.py link arm <name> <N>      # ADD N envelopes to the link's allowance (switches it on)
      python circle_king.py link disarm <name>       # switch the allowance off: cooldown and spending caps only
      python circle_king.py link clear <name> [--older-than <days>]
                                                     # remove what K2 has FINISHED with in the link's slot: the
                                                     # released receipts (k2/done/) and the cards (k2/refused/)
                                                     # older than <days> (default 30; 0 = all of them)

    `clear` touches only what K2 has finished with: it can be given with the Dragon up. For what it
    removes, the net goes too (a released receipt a queue names again is read from k2/done/).
    THERE IS NO COMMAND THAT TOUCHES THE LIVE RECEIPTS (k2/received/).

    Acts at once, on the link's own folder: it is run as K2's user, with the Dragon up or down.
    Exit code: 0 done, 1 not done (or, for `status`, an allowance that cannot be read), 2 wrong use.
    NOT in the manifest of commands, on purpose (OPERATOR_ONLY below): a circle must not be able to
    arm the allowance that bounds what a link makes it spend.
    """
    _load_dotenv()
    import circle_links
    import prince
    action = args[0] if args else "status"
    declared = circle_links.declared()

    def line(name):
        root, why = circle_links.write_root(name)
        if why:
            return f"{name}: NOT active — {why}"
        try:
            armed = prince.allowance(root, name, create=False)     # a read: it makes no folder
        except (OSError, ValueError, prince.MailboxOutsideRoot) as e:
            unreadable.append(name)
            return (f"{name}: active — its allowance CANNOT BE READ ({type(e).__name__}: {e}): the link is "
                    f"not read until it can. `link disarm {name}` removes the allowance; after that `link arm` sets a new one")
        if armed is None:
            return f"{name}: active — no allowance armed (cooldown and spending caps only)"
        return f"{name}: active — allowance armed, {armed[0] - armed[1]} envelope(s) left of {armed[0]}"

    unreadable: list = []
    if action == "status":
        if not declared:
            print("No links declared (CIRCLE_LINKS).")
        for name in declared:
            print(line(name))
        return 1 if unreadable else 0
    if action not in ("arm", "disarm", "clear") or len(args) < 2:
        print("Use: link status | link arm <name> <N> | link disarm <name> | link clear <name> [--older-than <days>]")
        return 2
    name = args[1]
    if name not in declared:
        print(f"'{name}' is not a link declared in CIRCLE_LINKS ({', '.join(declared) or 'none declared'}).")
        return 2
    root, why = circle_links.write_root(name)
    if why:
        print(f"Link '{name}' is not active ({why}): nothing was changed.")
        return 2
    if action == "clear":
        import time
        rest = list(args[2:])
        # With no --older-than: the Librarian's days, by the same rule as every other road
        # (prince.days_or_none); the Prince's own default if they are not a number of days.
        from circle_librarian import LibrarianConfig
        days = prince.days_or_none(LibrarianConfig().links_keep_days)
        if days is None:
            days = prince.KEEP_DAYS
        if rest:
            try:
                if rest[0] != "--older-than" or len(rest) != 2 or rest[1].strip().startswith("-"):
                    raise ValueError(rest)                # a minus is never a number of days, not even -0
                days = prince.days_or_none(rest[1])
                if days is None:
                    raise ValueError(rest[1])
            except ValueError:
                print(f"Use: link clear <name> [--older-than <days>], with <days> a number from 0 to "
                      f"{prince.MAX_KEEP_DAYS:g} (0 = all).")
                return 2
        before_ns = None if days == 0 else time.time_ns() - int(days * 86_400 * 1e9)
        try:
            done = prince.prune_slot(root, name, before_ns)
        except (OSError, prince.MailboxOutsideRoot) as e:
            print(f"Not done: {type(e).__name__}: {e}")
            return 1
        print(f"{name}: removed {done[prince.DONE]} released receipt(s) and {done[prince.REFUSED]} card(s) "
              + ("(all of them)" if before_ns is None else f"older than {days:g} day(s)")
              + ". The live receipts were not touched.")
        return 0
    try:
        if action == "arm":
            try:
                count = int(args[2]) if len(args) > 2 else 0
            except ValueError:
                count = 0
            if count < 1:
                print("Use: link arm <name> <N>, with N a number of envelopes, at least 1.")
                return 2
            granted, used = prince.arm(root, name, count)
            # The answer comes from the arming itself, not from a second read: a read that fails
            # right after the grant is on disk must not turn into «not done» (21/12, round 5).
            print(f"{name}: active — allowance armed, {granted - used} envelope(s) left of {granted}")
            return 0
        else:
            prince.disarm(root, name)
    except (OSError, ValueError, prince.MailboxOutsideRoot) as e:
        print(f"Not done: {e}")
        return 1
    print(line(name))
    return 1 if unreadable else 0


COMMANDS = {
    "link":     cmd_link,
    "list":     cmd_list,
    "note":     cmd_note,     "inbox":    cmd_inbox,     "status":   cmd_status,
    "hermit":   cmd_hermit,   "box":      cmd_box,       "temple":   cmd_temple,
    "main":     cmd_main,     "kid":      cmd_kid,       "training": cmd_training,
    "elder":    cmd_elder,
    # historical alias: same wrapper, so old scripts and old fingers keep working
    "analysis": cmd_elder,     "super":    cmd_super,
    "prune":    cmd_prune,    "stats":    cmd_stats,
    "tower":    cmd_tower,
}


# Commands of this CLI that are the OPERATOR's alone and stay out of the manifest the circles see.
# A closed list, by hand: `link arm` raises the allowance that bounds what a linked program can make
# K2 spend, and the figure that spends must not be the one that raises it.
OPERATOR_ONLY = frozenset({"link"})


def _check_manifest_sync():
    """Same drift check as king.py. 'box' collapses several manifest entries
    ('box create', 'box info', ...) into one CLI dispatch key that handles
    its own subcommands internally — compared by first word, not full name."""
    # The commands with palace=True belong to the PALACE, not to this kingdom:
    # RoyalGuard runs them (k2_recruit_scan / k2_recruit_data), and a cmd_*
    # wrapper here would be the error, not the fix. Without this filter the check
    # reported 'recruit_data' and 'recruit_scan' as missing at EVERY import of
    # this file — a warning on stderr for something correct, which is exactly
    # what the line about aliases below already existed to avoid.
    manifest_first_words = {c.name.split()[0]
                            for c in _k2.KINGDOM.commands if not c.palace}
    # ALIASES count as names. "analysis" is an alias of "elder" (it used to be a
    # manifest row of its own: same build, and the Oracle saw the duplicate
    # in the command list), but the wrapper in the table above stays —
    # it is exactly the compatibility the alias promises. Without this line the
    # check reported it as drift at EVERY import: a warning on stderr for
    # something correct, which is the quickest way to teach people to ignore real
    # warnings.
    manifest_first_words |= {a.split()[0]
                             for c in _k2.KINGDOM.commands if not c.palace
                             for a in c.aliases}
    # OPERATOR_ONLY is the opposite case, declared by hand: a command of this CLI that must NOT be in
    # the manifest. Without this line `link` was reported as drift at EVERY launch (review of the 3b
    # code, C5) — the false warning the two notes above exist to avoid. And if one day it does
    # appear in the manifest, THAT is the drift: it is said below.
    cli_names = set(COMMANDS.keys()) - OPERATOR_ONLY
    missing_in_manifest = cli_names - manifest_first_words
    missing_in_cli = manifest_first_words - cli_names - OPERATOR_ONLY
    exposed = sorted(OPERATOR_ONLY & manifest_first_words)
    if exposed:
        print(f"⚠️  circle_king.py: operator-only command(s) {exposed} are in k2_commands.py: a circle "
              f"could order what only the operator may do", file=sys.stderr)
    if missing_in_manifest or missing_in_cli:
        msg = ["⚠️  circle_king.py / k2_commands.py DRIFT DETECTED:"]
        if missing_in_manifest:
            msg.append(f"   in circle_king.py's COMMANDS but not in k2_commands.py: {sorted(missing_in_manifest)}")
        if missing_in_cli:
            msg.append(f"   in k2_commands.py but no cmd_* wrapper in circle_king.py: {sorted(missing_in_cli)}")
        print("\n".join(msg), file=sys.stderr)


_check_manifest_sync()

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(__doc__)
        sys.exit(0)
    # Only cmd_link returns a code (the others return None): 0 done, 1 not done, 2 wrong use.
    sys.exit(COMMANDS[sys.argv[1]](sys.argv[2:]) or 0)
