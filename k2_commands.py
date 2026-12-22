"""
k2_commands.py — Kingdom 2 (the Circle / thinking-debate-oracle kingdom) command manifest.

Same deal as k1_commands.py: one Command(...) per command, one build()
function that both circle_king.py's CLI and Pet/RoyalGuard call. Add a command
here once and it exists everywhere.

SECURITY NOTE ON --data / file-reading commands (training, elder, super):
The CLI tool (circle_king.py) is run by a human at a real terminal — a path
they type there is trusted, same as it always was. Pet receives free
chat text, where a path is NOT something you should trust blindly (it could
point anywhere the RoyalGuard process can read). So every build() that accepts a
file path takes a `trust_paths` flag: circle_king.py's cmd_* wrappers call
build(args, trust_paths=True); Pet/RoyalGuard always call with the default
(False), which restricts the file to PRINCESS_DROP_DIR. A path outside it
raises CommandError instead of silently reading it.

18/08 — THE JUSTIFICATION OF THE FENCE HAS CHANGED, THE FENCE HAS NOT. This line
used to say "the same folder that `batch` already trusts": K2 no longer has a `batch`
(decision of the King, DA_FARE item N), so the fence no longer inherits its
trust from anybody — it declares it. It is the folder where the Princess deposits,
period: that is the reason, and it already was before.
"""
from __future__ import annotations

import os
from pathlib import Path

from kingdom_manifest import Command, Kind, Risk, Kingdom, extract_flags, CommandError


def _read_data_file(name: str, trust_paths: bool) -> str:
    if trust_paths:
        p = Path(name)
        if not p.exists():
            raise CommandError(f"File non trovato: {name}")
        return p.read_text(encoding="utf-8")

    # Untrusted (Pet/chat) path: confined to the drop folder, no traversal.
    # palace_path(), not os.getenv with a fallback of its own: this is the security
    # FENCE on the drop folder, and it must point EXACTLY where
    # pet.py (which creates it) and royalguard.py (which writes into it) point. It was the last reader
    # left outside palace_paths.PALACE_PATHS, and it was the most delicate of the
    # seven: os.getenv does NOT cut inline comments, palace_path does, so
    # with a `PRINCESS_DROP_DIR=/x/drop  # nota` the two readers already today return
    # different strings. Local import: the command set stays light.
    from palace_paths import palace_path
    drop = Path(palace_path("PRINCESS_DROP_DIR")).resolve()
    candidate = (drop / name).resolve()
    if drop not in candidate.parents and candidate != drop:
        raise CommandError(
            f"Per sicurezza, da chat posso leggere solo file nella cartella drop. "
            f"Metti '{name}' in {drop} oppure usa il CLI direttamente."
        )
    if not candidate.exists():
        raise CommandError(f"File non trovato nella cartella drop: {name}")
    return candidate.read_text(encoding="utf-8")


def _build_note(args, trust_paths: bool = False):
    if not args:
        return None
    return {"type": "note", "text": " ".join(args)}


def _build_recruit_scan(args, trust_paths: bool = False):
    # Pure trigger like recruit_open: since 28/08 (item 114) the scan runs in K2,
    # so there is nothing to compute here — only the order. Same refusal
    # of spurious arguments (audit 11/08, §2.4): an argument typed by mistake
    # must say so, not vanish silently.
    if args:
        raise CommandError(
            f"recruit_scan non prende argomenti (ricevuto: {' '.join(args)!r}).")
    return {"type": "recruit_scan"}


def _build_recruit_open(args, trust_paths: bool = False):
    # Zero arguments expected: it is a pure trigger, K2 assembles all the data
    # (circle_alchemist.build_recruit_request), not this command. But an
    # argument typed by mistake ("recruit_open pippo") must say so, not
    # vanish silently (audit 11/08, §2.4).
    if args:
        raise CommandError(
            f"recruit_open non prende argomenti (ricevuto: {' '.join(args)!r}).")
    return {"type": "recruit_open"}


def _build_recruit_close(args, trust_paths: bool = False):
    # ONE argument: the session_id of the reunion to close. Not zero like the
    # two twins — and it is not an inconsistency: `recruit_scan` and `recruit_open`
    # are triggers with no object, this one says WHICH reunion, and the reunion is
    # exactly what ties the deposited verdict to the snapshot of the
    # handles. Without it, the closing would have to guess "the last one", which is the
    # kind of silent default that this tree does not keep.
    # Parsing only, zero I/O: the session_id is verified by K2, which is the kingdom
    # that holds those files.
    if len(args) != 1:
        raise CommandError(
            f"recruit_close prende un argomento — il session_id della riunione "
            f"(ricevuto: {' '.join(args) or 'niente'!r}).")
    return {"type": "recruit_close", "session_id": args[0]}


def _build_main(args, trust_paths: bool = False):
    remaining, flags = extract_flags(
        args,
        value_flags=(("context", "c", "ctx"), ("spins", "s", "spins"),
                     ("manifest", "m", "manifest")),
        bool_flags=(("no-manifest", None, "no_manifest"),
                    ("narrate", None, "narrate"),
                    ("pre-research", None, "pre_research")),
    )
    subject = " ".join(remaining).strip()
    if not subject:
        return None
    spins = flags.get("spins")
    try:
        spins = int(spins) if spins else 1
    except ValueError:
        raise CommandError(f"--spins deve essere un numero, ricevuto: {spins!r}")
    # Validated in the RANGE too, not only as a type: --spins 0 produced
    # a session with zero turns (range(1,1)) without a single error, and nothing
    # stopped --spins 100 (400 LLM calls). The hard cut lives anyway in
    # run_main_circle; here it is a speaking error instead of a silent
    # correction, because whoever writes a flag has an intention to respect.
    if spins < 1 or spins > 5:
        raise CommandError(f"--spins deve stare fra 1 e 5, ricevuto: {spins}")
    order = {
        "type": "main_circle",
        "subject": subject,
        "circle_context": flags.get("ctx") or "default",
        "spins": spins,
    }
    # manifest_ref on the Main Circle: the channel NOW exists (before it did not
    # exist at all) but stays OFF unless you ask for it. No environment default,
    # unlike kid/analysis — Formation A is the generic form
    # "answer a question", the dispatch power there has to be asked for.
    # The box rules anyway: a target outside box_targets is not even
    # rendered (Circle._manifest_block).
    if flags.get("no_manifest"):
        order["manifest_ref"] = None
    elif flags.get("manifest"):
        order["manifest_ref"] = flags["manifest"]
    # Consul's final narration: opt-in, it used to be an environment default turned on
    # on every Main Circle whose text was read by nobody. Now it
    # ends up in the session transcript.
    if flags.get("narrate"):
        order["consul_narration"] = True
    # The research BEFORE the opening (22/12): opt-in. Without it the Oracle opens on the
    # subject alone and the Elder searches after; on a question of FACTS the Oracle then
    # commits to a position before anybody has looked (seen live: it invented). With it,
    # one web search is made first, fenced, and read by the Oracle and by the Elder.
    # It SPENDS a search: the key is written only when asked.
    if flags.get("pre_research"):
        order["pre_research"] = True
    return order


def _build_kid(args, trust_paths: bool = False):
    remaining, flags = extract_flags(
        args,
        value_flags=(("context", "c", "ctx"), ("manifest", "m", "manifest")),
        bool_flags=(
            ("no-manifest", None, "no_manifest"),
            ("scout",       None, "scout_on"),
            ("no-scout",    None, "scout_off"),
        ),
    )
    subject = " ".join(remaining).strip()
    if not subject:
        return None
    order = {
        "type": "kid_circle",
        "subject": subject,
        "circle_context": flags.get("ctx") or "kingdom",
    }
    # manifest_ref tri-state on the wire too: omit key entirely = "use that
    # circle's own default" (KID_MANIFEST_DEFAULT, ON). --no-manifest = force
    # off for this session. --manifest NAME = force that specific manifest.
    if flags.get("no_manifest"):
        order["manifest_ref"] = None
    elif flags.get("manifest"):
        order["manifest_ref"] = flags["manifest"]
    # scout_enabled tri-state, same shape: omit = use KID_SCOUT_DEFAULT (on
    # when KID_SCOUT_ENABLED is unset or "1"; any other value turns it off).
    # --no-scout = force off explicitly for this session. --scout = force on,
    # whatever the env says.
    if flags.get("scout_off"):
        order["scout_enabled"] = False
    elif flags.get("scout_on"):
        order["scout_enabled"] = True
    return order


def _build_training(args, trust_paths: bool = False):
    remaining, flags = extract_flags(
        args, value_flags=(("context", "c", "ctx"), ("data", "d", "data"))
    )
    subject = " ".join(remaining).strip()
    if not subject:
        return None
    order = {"type": "training_circle", "subject": subject,
              "circle_context": flags.get("ctx") or "default"}
    if flags.get("data"):
        order["content"] = _read_data_file(flags["data"], trust_paths)
    return order


def _build_elder(args, trust_paths: bool = False):
    remaining, flags = extract_flags(
        args,
        value_flags=(("context", "c", "ctx"), ("data", "d", "data"), ("manifest", "m", "manifest")),
        bool_flags=(("kingdom", "k", "kingdom_flag"), ("no-manifest", None, "no_manifest")),
    )
    subject = " ".join(remaining).strip()
    if flags.get("kingdom_flag"):
        order = {
            "type": "elder_circle",
            "subject": subject or "Kingdom operational health",
            "circle_context": flags.get("ctx") or "kingdom",
            "include_kingdom_data": True,
        }
    elif not subject:
        return None
    else:
        order = {"type": "elder_circle", "subject": subject,
                  "circle_context": flags.get("ctx") or "default"}
    if flags.get("data"):
        order["content"] = _read_data_file(flags["data"], trust_paths)
    # manifest_ref tri-state: omit = use ELDER_MANIFEST_DEFAULT (ON today),
    # --no-manifest = force off for pure strategy/model/ROI sessions,
    # --manifest NAME = force that specific manifest.
    if flags.get("no_manifest"):
        order["manifest_ref"] = None
    elif flags.get("manifest"):
        order["manifest_ref"] = flags["manifest"]
    return order


def _build_temple_ask(args, trust_paths: bool = False):
    """The Temple (temple.py) chooses and packages the relevant files of any
    musebox — deterministic, zero LLM calls — then this builds
    the order for the Analysis Circle on that box. It is no longer
    tied only to 'code': --box chooses which musebox to use (default
    'code', the only one in use today), the same folder already synchronized via
    'temple sync ... --box quella_box'.

    manifest_ref is ALWAYS None here, hard-wired: no --manifest flag exposed
    on this command, by construction, for ANY box — same explicit
    principle as run_super_circle() in circle.py ("must stay
    true regardless of ELDER_MANIFEST_REF"). The Temple is meant for
    read-only analysis/review; if in the future a specific box should
    really need dispatch, that is a separate, deliberate decision,
    not something that this generic command must grant by default.

    trust_paths is not relevant here: temple.ask() reads only inside
    data2/museboxes/<box>/files/<project>/ (already synchronized via 'temple
    sync', CLI-only), never from an arbitrary path passed in this
    call — so it is safe even if in the future this command were
    exposed to an untrusted caller (chat/Princess).
    """
    remaining, flags = extract_flags(
        args, value_flags=(("top-n", None, "top_n"), ("max-chars", None, "max_chars"),
                            ("box", None, "box"))
    )
    if len(remaining) < 2:
        return None
    project      = remaining[0]
    request_text = " ".join(remaining[1:]).strip()
    if not request_text:
        return None

    import temple
    box = flags.get("box") or temple.DEFAULT_BOX
    kwargs = {"box": box}
    if flags.get("top_n"):
        kwargs["top_n"] = int(flags["top_n"])
    if flags.get("max_chars"):
        kwargs["max_chars"] = int(flags["max_chars"])
    try:
        content = temple.ask(project, request_text, **kwargs)
    except FileNotFoundError as e:
        raise CommandError(str(e))

    return {
        "type":           "elder_circle",
        "subject":        f"[{box}:{project}] {request_text}",
        "content":        content,
        "circle_context": box,
        "manifest_ref":   None,   # hard-wired — see the docstring above, for ANY box
    }


def _build_super(args, trust_paths: bool = False):
    remaining, flags = extract_flags(
        args,
        value_flags=(("context", "c", "ctx"), ("data", "d", "data")),
        bool_flags=(("scout", None, "scout_on"), ("no-scout", None, "scout_off")),
    )
    subject = " ".join(remaining).strip()
    if not subject:
        return None
    order = {"type": "super_circle", "subject": subject,
              "circle_context": flags.get("ctx") or "default"}
    if flags.get("data"):
        order["content"] = _read_data_file(flags["data"], trust_paths)
    # Scout of Phase 2 ONLY (the Elder's turn in the Kid Circle): the only point
    # of the 6 turns where external research can still enter — Phase 1
    # Analysis is unconditionally Scout-off because it already has the payload.
    # Key omitted = the method's default (SUPER_SCOUT_DEFAULT, on).
    if flags.get("scout_off"):
        order["scout_enabled"] = False
    elif flags.get("scout_on"):
        order["scout_enabled"] = True
    return order


COMMANDS = [
    Command(
        name="list", verb="list", kind=Kind.LOCAL,
        handler="k2_list",
        needs_mail=False,        # prints the manifest: no mail involved
        usage='list',
        princess_desc="Show every command Kingdom 2 understands",
    ),
    Command(
        name="note", verb="note",
        build=_build_note, risk=Risk.SAFE,
        usage='note <text>',
        princess_desc="Log a note for Kingdom 2 (no council mechanism here — just logged)",
        reply="Note sent to the Circle.",
    ),
    Command(
        name="inbox", verb="inbox", kind=Kind.LOCAL,
        handler="k2_inbox",
        usage='inbox',
        princess_desc="Read messages Kingdom 2 left for you",
    ),
    Command(
        name="status", verb="status", kind=Kind.LOCAL,
        handler="k2_status",
        usage='status',
        princess_desc="Kingdom 2 status — pending orders, unread messages",
    ),
    Command(
        name="recruit_scan", verb="recruit_scan",
        order_type="recruit_scan",
        # 28/08 (item 114, King) — it was Kind.LOCAL with a handler in the RoyalGuard:
        # the Palace queried the providers with ITS keys and wrote a
        # snapshot into a folder of its own. Now it is Kind.MAILBOX like recruit_open —
        # a pure trigger: the scan runs in K2, which is the kingdom that already keeps
        # the catalog.
        # ⚠ The manual brake that was there (look at the snapshot and delete it if
        # it came out badly) is replaced by two things in K2's branch, not by nothing:
        # the guard on the EMPTY catalog — which does not make the current one step down — and the
        # two copies of the store. Decision of the King, 28/08.
        build=_build_recruit_scan,
        palace=True,
        usage='recruit_scan',
        princess_desc="Refresh the model catalogue: K2 asks the providers what exists today, with prices and deprecations, and stores it. No reunion starts",
        reply="Catalogue scan queued for K2.",
    ),
    Command(
        name="recruit_close", verb="recruit_close",
        order_type="recruit_close",
        # Kind.MAILBOX like the two twins: no computation on the Palace side. The
        # real work (remapping the handles, running the gate, writing
        # the rows) lives in `circle_alchemist.close_recruit_request`, where
        # the data is.
        build=_build_recruit_close,
        palace=True,
        usage='recruit_close <session_id>',
        princess_desc="Close a recruit reunion: read the deposited choices, map them back to the real models and derive the env lines, with each refusal written next to it",
        reply="Recruit close queued for K2.",
    ),
    Command(
        name="recruit_open", verb="recruit_open",
        order_type="recruit_open",
        # Kind.MAILBOX (default, no need to declare it): there is NO
        # computation to do on the Palace side — it is a pure trigger. build() returns
        # the order, the generic dispatch (_dispatch_mailbox) writes it into K2's
        # mail by itself: no dedicated handler in royalguard.py.
        # 28/08 — since item 114 `recruit_scan` too has this form: they were
        # two LOCAL commands of the Palace, now they are two identical triggers and
        # the only difference is what K2 does when it receives them.
        # palace=True: it belongs to the Palace because it is the King who fires it
        # (origin="princess", see CIRCLE_ORIGINS in circle_dragon.py) — but
        # here it STARTS a circle, it does not merely update the catalog: see
        # the 'recruit_open' branch in circle_dragon._handle_king_order.
        build=_build_recruit_open,
        palace=True,
        usage='recruit_open',
        princess_desc="Open the recruit reunion: K2 stages its own data, the Inspector reads the whole staging and produces the verdict, and the Kid Circle starts with verdict, catalogue and wiring for its three turns",
        reply="Recruit reunion queued for K2.",
    ),
    Command(
        name="hermit", verb="hermit", kind=Kind.LOCAL,
        handler="k2_hermit",
        usage='hermit <file.md> --reunion x [--name x] [--domain x]',
        princess_desc="Feed external research into a box's Elder memory (not yet wired into chat — use the CLI)",
    ),
    Command(
        name="prune", verb="prune", kind=Kind.LOCAL,
        handler="k2_prune",
        usage='prune',
        princess_desc="Trigger the Librarian's cleanup pass now, instead of waiting for the periodic trigger (not yet wired into chat — use the CLI)",
    ),
    Command(
        name="stats", verb="stats", kind=Kind.LOCAL,
        handler="k2_stats",
        usage='stats',
        princess_desc="Row counts and file sizes for everything the Librarian tracks — read-only, no cleanup triggered (not yet wired into chat — use the CLI)",
    ),
    Command(
        name="tower", verb="tower", kind=Kind.LOCAL,
        handler="k2_tower",
        usage='tower [category] [--full]',
        # SHORT description on purpose: `test_princess_context [7]` measures the
        # Princess's turn, and every manifest row ends up in it.
        # The first draft of this item made it overshoot by 51 characters —
        # the guard did its job, and the right answer is to shorten
        # the description, not to raise the threshold.
        princess_desc="Read the failure Tower: what failed, how often, why (read-only)",
    ),
    Command(
        name="main", verb="main",
        build=_build_main, risk=Risk.SAFE,
        usage='main <subject> [--context x] [--spins n] [--manifest <key> | --no-manifest] [--narrate] '
              '[--pre-research]',
        princess_desc="Main Circle — Oracle to Elder to Kid to Oracle",
        reply="Main Circle started.",
    ),
    Command(
        name="kid", verb="kid",
        build=_build_kid, risk=Risk.SAFE,
        usage='kid <problem> [--context x] [--manifest <key> | --no-manifest]',
        princess_desc="Kid Circle — reactive auto-healing or manual problem review",
        reply="Kid Circle started.",
    ),
    Command(
        name="training", verb="training",
        build=_build_training, risk=Risk.SAFE,
        usage='training <subject> [--context x] [--data file]',
        princess_desc="Training Circle — same sequence as the Analysis Circle with another purpose: it weighs new material to decide what is worth remembering. High priority for the Muse",
        reply="Training Circle started.",
    ),
    Command(
        name="elder", verb="elder",
        build=_build_elder, risk=Risk.SAFE,
        # "analysis" is an ALIAS, not a manifest row of its own. It used to be: two
        # Commands with the SAME build, and anyone iterating KINGDOM.commands saw
        # two of them — in particular Circle._build_manifest_block, which renders
        # one row per command, so the Oracle found the same circle
        # under two names and no way to know they were the same thing.
        # As an alias the compatibility promised by the FAQ holds intact: whoever
        # writes "analysis" in chat goes through Registry.find_command ->
        # Command.matches_verb, which scans (verb, *aliases). The CLI is not even
        # involved, it has a table of its own ("analysis": cmd_elder in
        # circle_king.py) and cmd_elder resolves by_name("elder").
        # NB: by_name() resolves NAMES, not aliases — by_name("analysis") is now
        # None, and that is correct. If free text has to be resolved, the way is
        # find_command/matches_verb, the same one that Pet uses.
        aliases=("analysis",),
        usage='elder <subject> [--context x] [--data file] [--manifest <key> | --no-manifest] | elder --kingdom'
              '   (alias storico: "analysis")',
        princess_desc="Elder Circle — the Elder speaks first and the Kid attacks the Elder: same three figures as the Main Circle, different order. Attached data is optional; --kingdom loads the kingdom's own data",
        reply="Elder Circle started.",
    ),
    Command(
        name="super", verb="super",
        build=_build_super, risk=Risk.SAFE,
        usage='super <subject> [--context x] [--data file] [--scout | --no-scout]',
        princess_desc="Super Circle — Analysis + Kid Circle combined, 6 turns, premium/slow",
        reply="Super Circle started (6 turns, slower).",
    ),
    Command(
        name="box list", verb="box list", kind=Kind.LOCAL,
        handler="k2_box_list",
        usage='box list',
        princess_desc="List memory boxes (not yet wired into chat — use the CLI)",
    ),
    Command(
        name="box create", verb="box create", kind=Kind.LOCAL,
        handler="k2_box_create",
        usage='box create <name> [--db path | --shared-db] [--label text] '
              '[--profile name] [--domains d1,d2,...] [--no-compress | --compress] '
              '[--scout | --no-scout | --scout-inherit] [--grade premium|standard|follow]',
        princess_desc="Create a new memory box (not yet wired into chat — use the CLI). "
                   "--scout pins Kid's web research on/off for this box; --grade pins "
                   "this box to premium/standard regardless of the Circle-wide switch",
    ),
    Command(
        name="box info", verb="box info", kind=Kind.LOCAL,
        handler="k2_box_info",
        usage='box info <context>',
        princess_desc="Stats for one memory box (not yet wired into chat — use the CLI)",
    ),
    Command(
        name="box export", verb="box export", kind=Kind.LOCAL,
        handler="k2_box_export",
        usage='box export <context> <output.json>',
        princess_desc="Export a memory box to JSON (not yet wired into chat — use the CLI)",
    ),
    Command(
        name="temple sync", verb="temple sync", kind=Kind.LOCAL,
        handler="k2_temple_sync",
        usage='temple sync <project> <source_folder> [--box name] [--max-kb N]',
        princess_desc="Deterministic, filtered copy+index of a project into a musebox's file area (default box: code) — CLI-only, reads an arbitrary local path so never chat-reachable",
    ),
    Command(
        name="temple list", verb="temple list", kind=Kind.LOCAL,
        handler="k2_temple_list",
        usage='temple list <project> [--box name]',
        princess_desc="List the indexed files for a synced musebox project (default box: code) — CLI-only",
    ),
    Command(
        name="temple select", verb="temple select", kind=Kind.LOCAL,
        handler="k2_temple_select",
        usage='temple select <project> <request> [--box name] [--top-n N]',
        princess_desc="Preview which files 'pesca on demand' would pick for a request, without running a Circle — CLI-only",
    ),
    Command(
        name="temple ask", verb="temple ask",
        build=_build_temple_ask, risk=Risk.SAFE,
        usage='temple ask <project> <request> [--box name] [--top-n N] [--max-chars N]',
        princess_desc="The Temple selects relevant files (no LLM) then runs the Analysis Circle on that box (default: code) — manifest always off",
        reply="The Temple picked the files and started the Analysis Circle.",
    ),
]

KINGDOM = Kingdom(
    key="k2",
    label="Kingdom 2 — the Circle",
    commands=COMMANDS,
    mail_dir_env="K2_MAIL_DIR",     # manual override fallback only, see source_env_var
    mail_dir_default="kingdom2_mail",
    default=False,
    # Preferred resolution path — read straight from K2's own env file
    # (path given by K2_ENV_FILE in .env.princess). This is what actually
    # fixed the stale-copy bug: K2's real mail dir changed and the old
    # hand-copied K2_MAIL_DIR in .env.princess silently didn't follow.
    source_env_var="K2_ENV_FILE",
    # 03/08 — it MUST follow the rename of DA_FARE §26. The field's default is
    # "KINGDOM_MAIL_DIR", the name K2 had before: leaving it, resolve_mail_dir
    # would have looked in .env.k2 for a row that no longer exists, would have fallen on
    # fallback 2 (K2_MAIL_DIR, the hand-made copy in .env.princess) and the Princess
    # would have written into the OLD mailbox without an error. It is the very same
    # failure that this field was invented to close — see its
    # docstring in kingdom_manifest.py, which tells of it already happening once.
    source_mail_var="CIRCLE_MAIL_DIR",
)
