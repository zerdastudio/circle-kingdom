#!/usr/bin/env python3
"""
test_k2_offline.py — accettazione K2 OFFLINE, senza chiavi e senza rete.

Complementare a test_k2.py, non sostitutivo: quello prova che i modelli
rispondono (costa, serve la rete), questo prova che il CABLAGGIO regge —
registro musebox, prompt e file per box, tetto dei bersagli, memoria
dell'Elder, scrittura della Musa, claim dei transcript, i due cancelli di
dispaccio. Gira in pochi secondi, non tocca nessun DB di produzione
(tutto sotto una cartella temporanea) e non spende un centesimo.

  python test_k2_offline.py            # tutte le suite
  python test_k2_offline.py --solo D   # solo la suite D

Suite:
  A  registro musebox            (circle_monk)
  B  prompt e file per box       (circle.py)
  C  memoria dell'Elder          (elder_memory)
  D  cancello del dispaccio      (circle; il Principe e' uscito il 31/10)
  E  scrittura della Musa        (muse)
  F  transcript e box-aware      (circle_dragon)
"""
from __future__ import annotations
import os, sys, json, math, time, random, asyncio, sqlite3, struct, logging, tempfile

logging.disable(logging.CRITICAL)

# ── isolamento: nessun percorso di produzione viene toccato ───────────────────
TMP = tempfile.mkdtemp(prefix="k2_offline_")
os.environ["TEMPLE_ROOT"]           = os.path.join(TMP, "museboxes")
os.environ["CIRCLE_TRANSCRIPT_DIR"] = os.path.join(TMP, "museboxes")
os.environ["CIRCLE_KINGDOM_DB"]     = os.path.join(TMP, "monk2.db")
os.environ["ELDER_WISDOM_DB"]       = os.path.join(TMP, "global.db")
# 22/08 — mancava. CircleTower() legge KINGDOM2_TOWER_DIR e il suo ripiego
# (circle_paths.py) e' relativo alla cwd DI PROPOSITO (root del Regno, non
# /tmp): qui non era isolato come gli altri quattro, quindi restava sul
# ripiego. Non esplodeva perche' finora questo banco girava sempre con
# cwd=/tmp per un'altra ragione (working_dir del container); da quando
# censimento.py (DA_FARE voce Q, 21/08) lo lancia con cwd=ROOT per farlo
# trovare gli ALTRI banchi i loro file "accanto a se'", la stessa cwd rende
# scrivente questa scrittura verso una root che nel container e' read-only —
# P9. Isolato come gli altri quattro, non e' piu' un ripiego che dipende
# dalla cwd di chi lancia.
os.environ["KINGDOM2_TOWER_DIR"]    = os.path.join(TMP, "circle_tower")
os.environ["CIRCLE_MAIL_DIR"]       = os.path.join(TMP, "mail2")
os.environ["MUSE_CLAIM_STALE_SEC"]  = "2"
for k in ("GEMINI_API_KEY", "OPENAI_API_KEY"):
    os.environ.setdefault(k, "offline-dummy")

GREEN, RED, DIM, RST = "\033[92m", "\033[91m", "\033[2m", "\033[0m"
_R: list[tuple] = []
_SUITE = ""

def chk(name, cond, detail=""):
    _R.append((bool(cond), _SUITE, name, detail))
    mark = f"{GREEN}PASS{RST}" if cond else f"{RED}FAIL{RST}"
    print(f"  {mark}  {name}" + (f"   {DIM}[{detail}]{RST}" if detail else ""))

def head(letter, title):
    global _SUITE
    _SUITE = letter
    print(f"\n{letter}. {title}")

# ── embedding finti, deterministici: nessuna API, nessuna rete ───────────────
import fixture_neighbour  # noqa: F401,E402  (the neighbouring kingdom, as a fixture: see that file)
import elder_memory as EM
from elder_memory import (WisdomMemory, Domain, EMBEDDING_DIM, OVERFETCH_K,
                          serialize_f32)

def _unit(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]

_rnd = random.Random(11)
Q    = _unit([_rnd.gauss(0, 1) for _ in range(EMBEDDING_DIM)])
_ORT = _unit([_rnd.gauss(0, 1) for _ in range(EMBEDDING_DIM)])
NEAR = _unit([0.98 * a + 0.02 * b for a, b in zip(Q, _ORT)])

async def _fake_embed(text, task_type="RETRIEVAL_DOCUMENT"):
    return NEAR if "ZZNEAR" in text else Q
EM.get_embedding = _fake_embed


class FakeMail:
    def __init__(self): self.sent = []
    def notify(self, kind, msg): self.sent.append((kind, msg))


# ══ A — REGISTRO MUSEBOX ══════════════════════════════════════════════════════
async def suite_A():
    head("A", "Registro musebox (circle_monk)")
    from circle_monk import CircleMonk, _normalize_targets
    m = CircleMonk(os.environ["CIRCLE_KINGDOM_DB"])

    kingdom = await m.get_reunion("kingdom")
    chk("box seminate al primo avvio", kingdom is not None)
    chk("kingdom nasce con bersaglio k1", kingdom["box_targets"] == "k1", kingdom["box_targets"])
    chk("kingdom ha memoria dedicata", kingdom["memory_db_path"] == "elder/kingdom.db")
    chk("default resta sul pool globale", (await m.get_reunion("default"))["memory_db_path"] == "")

    # preserve-on-update su tutti i campi
    await m.register_reunion("acme", profile="client_general", label="ACME",
                             memory_domains=["business", "cross_domain"], budget_usd=7.5,
                             memory_db_path="elder/acme.db", box_targets="",
                             box_prompts={"elder": "Parla di ROI."},
                             box_files={"elder": ["roi.md"]},
                             muse_compress_allowed=False, kid_scout_enabled=0,
                             grade_pin="premium")
    await m.register_reunion("acme", budget_usd=9.0)       # bump di routine
    r = await m.get_reunion("acme")
    chk("il campo passato viene aggiornato", r["budget_usd"] == 9.0, str(r["budget_usd"]))
    for f, exp in [("profile", "client_general"), ("label", "ACME"),
                   ("memory_db_path", "elder/acme.db"), ("grade_pin", "premium"),
                   ("kid_scout_enabled", 0), ("muse_compress_allowed", 0)]:
        chk(f"preserve-on-update: {f}", r[f] == exp, f"{r[f]!r}")
    chk("preserve-on-update: box_prompts", r["box_prompts"] == {"elder": "Parla di ROI."})
    chk("preserve-on-update: box_files", r["box_files"] == {"elder": ["roi.md"]})
    chk("preserve-on-update: memory_domains", r["memory_domains"] == ["business", "cross_domain"])

    await m.set_box_prompts_role("acme", "kid", "Sii spietato.", op="set")
    await m.set_box_prompts_role("acme", "kid", "   ", op="set")
    chk("stringa vuota rifiutata, non e' una cancellazione",
        (await m.get_reunion("acme"))["box_prompts"].get("kid") == "Sii spietato.")
    await m.set_box_prompts_role("acme", "kid", None, op="clear")
    chk("clear toglie il ruolo", "kid" not in (await m.get_reunion("acme"))["box_prompts"])

    await m.set_box_files("acme", {"elder": ["a.md", 42, "", "b.md"], "oracle_close": []})
    bf = (await m.get_reunion("acme"))["box_files"]
    chk("elementi non-stringa scartati", bf.get("elder") == ["a.md", "b.md"], str(bf))
    chk("ruolo con lista vuota scartato", "oracle_close" not in bf)

    chk("box registrata -> il suo DB", await m.get_memory_db_path("acme") == "elder/acme.db")
    chk("box sconosciuta -> DB isolato, non il pool",
        await m.get_memory_db_path("mai_vista") == "elder/mai_vista.db")
    chk("traversal sanificato",
        await m.get_memory_db_path("../../tmp/pwn") == "elder/tmp_pwn.db")

    chk("bersagli: registro assente -> nega", CircleMonk.box_may_target(None, "k1") is False)
    chk("bersagli: lista vuota -> nega", CircleMonk.box_may_target({"box_targets": ""}, "k1") is False)
    chk("bersagli: kingdom -> k1", CircleMonk.box_may_target(kingdom, "k1") is True)
    chk("bersagli: kingdom -> k2 nega", CircleMonk.box_may_target(kingdom, "k2") is False)
    chk("csv normalizzato una volta sola", _normalize_targets(" K1 , k1,k2 ") == "k1,k2")
    m.close()


# ══ B — PROMPT E FILE PER BOX ═════════════════════════════════════════════════
async def suite_B():
    head("B", "Prompt e file di riferimento per box (circle.py)")
    from circle import Circle, BOX_FILES_MAX_CHARS, BOX_FILES_ROOT
    box = "acme"
    fdir = os.path.join(BOX_FILES_ROOT, box, "files")
    os.makedirs(os.path.join(fdir, "proj"), exist_ok=True)
    open(os.path.join(fdir, "roi.md"), "w").write("ROI DATA 2026")
    open(os.path.join(fdir, "proj", "nested.md"), "w").write("NESTED OK")
    open(os.path.join(fdir, "huge.md"), "w").write("X" * (BOX_FILES_MAX_CHARS + 5000))
    open(os.path.join(fdir, "small.md"), "w").write("SMALL")
    open(os.path.join(BOX_FILES_ROOT, "segreto.md"), "w").write("SEGRETO DI UN'ALTRA BOX")

    c = Circle(smuggler=None, elder_memory=None,
               box_prompts={"elder": "extra elder"},
               box_files={"elder": ["roi.md", "proj/nested.md"],
                          "kid": ["../segreto.md", "/etc/passwd", "assente.md"],
                          "oracle_close": ["huge.md", "small.md"]},
               box_name=box, box_targets="k1")

    chk("prompt del ruolo iniettato", c._role_extra_prompt("elder") == "extra elder")
    chk("ruolo senza prompt -> stringa vuota", c._role_extra_prompt("consul") == "")

    blk = await c._role_files("elder")
    chk("file letti e iniettati", "ROI DATA 2026" in blk and "NESTED OK" in blk)
    chk("blocco recintato dal Mastino", "BOX_FILES" in blk)

    kid = await c._role_files("kid")
    chk("traversal scartato", "SEGRETO" not in kid)
    chk("percorso assoluto scartato", "root:" not in kid)
    chk("file mancante -> nota, non eccezione", "not readable" in kid or "discarded" in kid)

    orc = await c._role_files("oracle_close")
    chk("primo file oltre il tetto viene TRONCATO", "TRUNCATED" in orc)
    chk("tetto rispettato", len(orc) < BOX_FILES_MAX_CHARS + 2000, str(len(orc)))
    chk("i saltati sono elencati per nome", "small.md" in orc)

    chk("manifest mostrato per un bersaglio ammesso", bool(c._manifest_block("k1")))
    chk("manifest negato fuori dal tetto", c._manifest_block("k2") == "")
    chk("tetto vuoto -> nessun manifest",
        Circle(smuggler=None, box_name=box, box_targets="")._manifest_block("k1") == "")


# ══ C — MEMORIA DELL'ELDER ════════════════════════════════════════════════════
async def suite_C():
    head("C", "Memoria dell'Elder (elder_memory)")
    mem = WisdomMemory(os.path.join(TMP, "wisdom.db"))

    await mem.add_pattern("p", "## P\nsalita", Domain.BUSINESS, confidence=0.5)
    await mem.add_pattern("cert", "## P\ncertificata", Domain.BUSINESS, confidence=0.5, certified=True)
    def st(pid="p"):
        r = mem.conn.execute("SELECT epistemic_status s, confidence_score c, confirmation_count n "
                             "FROM wisdom_patterns WHERE id=?", [pid]).fetchone()
        return r["s"], round(r["c"], 4), r["n"]
    chk("nuovo pattern -> QUARANTINE", st()[0] == "QUARANTINE")
    chk("certificato -> ACTIVE a 0.90", st("cert")[:2] == ("ACTIVE", 0.9))

    await mem.confirm_pattern("p", 0.9)
    chk("nessuna promozione sotto 0.65", st() == ("QUARANTINE", 0.62, 2), str(st()))
    await mem.confirm_pattern("p", 0.9)
    chk("ACTIVE a 2 conferme e >= 0.65", st()[0] == "ACTIVE", str(st()))
    for _ in range(2):
        await mem.confirm_pattern("p", 0.9)
    chk("CORE a 5 conferme, mai un salto", st() [0] == "CORE" and st()[2] == 5, str(st()))
    before = st()[1]
    await mem.confirm_pattern("p", 0.05)
    chk("CORE non scende mai", st()[1] >= before, f"{before} -> {st()[1]}")

    await mem.add_pattern("act", "## P\nattiva", Domain.BUSINESS, confidence=0.7, certified=True)
    b = st("act")[1]; await mem.confirm_pattern("act", 0.2)
    chk("ACTIVE decade x0.97 solo se contraddetta",
        abs(st("act")[1] - b * 0.97) < 1e-6, f"{b} -> {st('act')[1]}")

    await mem.add_pattern("nuovo", "## P\nsostituisce", Domain.BUSINESS,
                          confidence=0.6, certified=True, supersedes_id="act")
    chk("supersedes -> DEPRECATED atomico", st("act")[0] == "DEPRECATED")

    # scoping e finestra k-NN
    await mem.add_pattern("gold", "## P\nZZNEAR validata", Domain.CIRCLE_STRATEGY,
                          confidence=0.8, certified=True)
    await mem.add_pattern("cross", "## P\nZZNEAR trasversale", Domain.CROSS_DOMAIN,
                          confidence=0.8, certified=True)
    got = {r["id"] for r in await mem.retrieve("interrogazione", Domain.CIRCLE_STRATEGY, top_k=5)}
    chk("cross_domain sempre incluso", "cross" in got, str(sorted(got)))
    chk("altri domini esclusi", "p" not in got, str(sorted(got)))

    for i in range(OVERFETCH_K + 10):
        await mem.add_pattern(f"q{i}", f"## P\nipotesi {i}", Domain.CIRCLE_STRATEGY,
                              confidence=0.5, certified=False)
    for i in range(OVERFETCH_K + 10):
        await mem.add_pattern(f"z{i}", f"## P\naltro dominio {i}", Domain.CODE_PATTERNS,
                              confidence=0.9, certified=True)
    got2 = {r["id"] for r in await mem.retrieve("interrogazione", Domain.CIRCLE_STRATEGY, top_k=5)}
    chk("la coda in QUARANTINE non svuota il risultato", "gold" in got2,
        f"quarantena={OVERFETCH_K+10}, altro dominio={OVERFETCH_K+10}, k={OVERFETCH_K}, got={sorted(got2)}")
    mem.conn.execute("UPDATE wisdom_patterns SET epistemic_status='DEPRECATED' WHERE id LIKE 'q%'")
    mem.conn.commit()
    got3 = {r["id"] for r in await mem.retrieve("interrogazione", Domain.CIRCLE_STRATEGY, top_k=5)}
    chk("nemmeno la coda in DEPRECATED", "gold" in got3, str(sorted(got3)))

    # integrita' dell'indice vettoriale
    try:
        await mem.add_pattern("dup", "## P\nprima", Domain.BUSINESS, confidence=0.6, certified=True)
        await mem.add_pattern("dup", "## P\nseconda", Domain.BUSINESS, confidence=0.6, certified=True)
        v = mem.conn.execute("SELECT COUNT(*) c FROM vec_wisdom WHERE id='dup'").fetchone()["c"]
        chk("riscrivere un id esistente non solleva", True)
        chk("un solo vettore per pattern", v == 1, f"righe={v}")
    except Exception as e:
        chk("riscrivere un id esistente non solleva", False, f"{type(e).__name__}: {e}")
    mem.conn.execute("DELETE FROM wisdom_patterns WHERE id='dup'"); mem.conn.commit()
    chk("nessun vettore orfano dopo una cancellazione",
        mem.conn.execute("SELECT COUNT(*) c FROM vec_wisdom WHERE id='dup'").fetchone()["c"] == 0)
    mem.close()


# ══ D — CANCELLO DEL DISPACCIO ════════════════════════════════════════════════
async def suite_D():
    head("D", "Il cancello del dispaccio (circle; il secondo, nel Principe, e' uscito il 31/10)")
    from circle_monk import CircleMonk
    from circle import Circle
    monk = CircleMonk(os.environ["CIRCLE_KINGDOM_DB"])
    kingdom = await monk.get_reunion("kingdom")
    c = Circle(smuggler=None, box_name="kingdom", box_targets=kingdom["box_targets"])
    chk("il cancello del Cerchio: kingdom puo' comandare k1", bool(c._manifest_block("k1")) is True)
    chk("e non k2", bool(c._manifest_block("k2")) is False)
    monk.close()


# ══ E — SCRITTURA DELLA MUSA ══════════════════════════════════════════════════
def _turn(text):
    from muse import MuseTurn
    return MuseTurn(figure="elder", turn_number=1, output=text, cost_usd=0.0)

async def suite_E():
    head("E", "Scrittura della Musa in memoria (muse)")
    from muse import (MuseSession, apply_muse_to_memory, apply_muse_to_memory_v2,
                      parse_muse_output, _calibrate_confidence)

    chk("pavimento muse_derived", _calibrate_confidence(0.10) == 0.45)
    chk("tetto 0.75 sui nuovi", _calibrate_confidence(0.99) == 0.75)
    chk("pavimento training_circle", _calibrate_confidence(0.10, "training_circle") == 0.55)
    chk("certified fisso a 0.90", _calibrate_confidence(0.10, "certified") == 0.90)
    chk("tipo ignoto -> pavimento base", _calibrate_confidence(0.10, "banana") == 0.45)
    chk("fence markdown tolto",
        bool(parse_muse_output('```json\n{"add":[{"pattern_text":"x","domain":"business","confidence":0.6}]}\n```')["add"]))
    chk("JSON rotto -> nessuna scrittura, nessuna eccezione",
        parse_muse_output("{non valido")["add"] == [])

    mem = WisdomMemory(os.path.join(TMP, "muse.db"))
    ms = MuseSession(session_id="aaaaaaaa-1", source_sessions=["s1"], started_at="", formation="M")
    ms.turns = [_turn("candidate-1"), _turn("APPROVE"),
                _turn(json.dumps({"add": [{"pattern_text": "## P\nuno",
                                           "domain": "business", "confidence": 0.70}]}))]
    ms = await apply_muse_to_memory(ms, mem, "muse_test")
    row = mem.conn.execute("SELECT * FROM wisdom_patterns WHERE id LIKE 'muse-aaaaaaaa%'").fetchone()
    chk("Formation M scrive il pattern", row is not None and ms.entries_added == 1)
    chk("nasce sempre in QUARANTINE", row and row["epistemic_status"] == "QUARANTINE")

    await mem.add_pattern("vecchio", "## P\nda fondere", Domain.BUSINESS, confidence=0.6, certified=True)
    await mem.add_pattern("obsoleto", "## P\nda ritirare", Domain.BUSINESS, confidence=0.6, certified=True)
    mail = FakeMail()
    ms2 = MuseSession(session_id="bbbbbbbb-2", source_sessions=["s1", "s2"], started_at="", formation="M+")
    ms2.turns = [_turn("t1"), _turn("t2"), _turn("t3"), _turn("t4"), _turn(json.dumps({
        "add":       [{"pattern_text": "## P\ndue", "domain": "code_patterns", "confidence": 0.70}],
        "update":    [{"id": "vecchio", "confidence_delta": 0.10, "merge_text": "## P\ntesto fuso"}],
        "deprecate": [{"id": "obsoleto", "reason": "superato"}],
        "flag_for_king": [{"pattern_text": "contraddice il CORE", "conflicts_with": "core-1",
                           "conflict_type": "direct", "domain": "business"}]}))]
    ms2 = await apply_muse_to_memory_v2(ms2, mem, "muse_test2", royal_mail=mail,
                                        source_type="training_circle")
    new = mem.conn.execute("SELECT * FROM wisdom_patterns WHERE id LIKE 'muse-bbbbbbbb%'").fetchone()
    old = mem.conn.execute("SELECT * FROM wisdom_patterns WHERE id='vecchio'").fetchone()
    dep = mem.conn.execute("SELECT * FROM wisdom_patterns WHERE id='obsoleto'").fetchone()
    chk("M+ add", new is not None and ms2.entries_added == 1)
    chk("M+ rispetta source_type", new and new["confidence_score"] >= 0.55, str(new["confidence_score"]))
    chk("M+ dominio dal payload", new and new["domain_tag"] == "code_patterns")
    chk("M+ update con merge_text", old and "fuso" in old["pattern_text"])
    chk("M+ deprecate", dep and dep["epistemic_status"] == "DEPRECATED")
    chk("M+ flag_for_king va al Re", any(k == "muse_conflict_review" for k, _ in mail.sent))

    ms3 = MuseSession(session_id="cccccccc-3", source_sessions=["s1"], started_at="", formation="M")
    ms3.turns = [_turn("x"), _turn("y"), _turn(json.dumps({"add": [
        {"pattern_text": "## P\ntre", "domain": "dominio_inventato", "confidence": 0.6}]}))]
    await apply_muse_to_memory(ms3, mem, "muse_test3")
    r3 = mem.conn.execute("SELECT domain_tag FROM wisdom_patterns WHERE id LIKE 'muse-cccccccc%'").fetchone()
    chk("dominio inventato -> cross_domain", r3 and r3["domain_tag"] == "cross_domain")

    before = mem.conn.execute("SELECT COUNT(*) c FROM wisdom_patterns").fetchone()["c"]
    ms4 = MuseSession(session_id="dddddddd-4", source_sessions=["s1"], started_at="", formation="M")
    ms4.turns = [_turn("x"), _turn("REJECT: tutto")]
    ms4 = await apply_muse_to_memory(ms4, mem, "muse_test4")
    after = mem.conn.execute("SELECT COUNT(*) c FROM wisdom_patterns").fetchone()["c"]
    chk("Kid che approva 0: nessuna scrittura", before == after and ms4.entries_added == 0)
    mem.close()


# ══ F — TRANSCRIPT E INSTRADAMENTO ════════════════════════════════════════════
async def suite_F():
    head("F", "Transcript e instradamento box-aware (circle_dragon)")
    import circle_dragon as CD
    from circle_monk import CircleMonk
    from pathlib import Path

    monk = CircleMonk(os.environ["CIRCLE_KINGDOM_DB"])
    await monk.register_reunion("privata", memory_db_path="elder/privata.db",
                                muse_compress_allowed=False)
    await monk.register_reunion("pubblica", memory_db_path="elder/pubblica.db")

    d = CD.CircleDragon.__new__(CD.CircleDragon)      # niente daemon, solo i metodi
    d.monk, d.mail, d.memory, d.muse, d.smuggler = monk, FakeMail(), None, None, None
    d._muse_boxes = {}

    root = Path(CD.TRANSCRIPT_DIR)
    def write_tx(box, sid, prio="normal"):
        p = root / box / "sessions"; p.mkdir(parents=True, exist_ok=True)
        f = p / f"{sid}.json"
        f.write_text(json.dumps({"session_id": sid, "circle_context": box, "muse_priority": prio,
                                 "turns": [{"figure": "elder", "output": "lezione"}]}), encoding="utf-8")
        return f

    f1 = write_tx("pubblica", "s-1")
    f2 = write_tx("pubblica", "s-2", prio="high")
    write_tx("privata", "s-p")

    g = await d._load_unprocessed_transcripts(10)
    chk("box privata mai minata (muse_compress_allowed=0)", "privata" not in g, str(list(g)))
    chk("box pubblica raccolta", len(g.get("pubblica", [])) == 2)
    chk("alta priorita' per prima", g["pubblica"][0][3] == "high")

    d.mail = FakeMail()
    chk("force_muse su box privata rifiutato e notificato",
        await d._load_unprocessed_transcripts(10, only_context="privata") == {}
        and any(k == "muse_refused" for k, _ in d.mail.sent))

    claimed = d._claim_transcripts([f1, f2])
    chk("claim atomico .json -> .musing", len(claimed) == 2 and not f1.exists())
    chk("un secondo claim non ruba nulla", d._claim_transcripts([f1, f2]) == {})
    d._unclaim_transcripts(list(claimed.values()))
    chk("unclaim rimette in coda", f1.exists() and f2.exists())

    c2 = d._claim_transcripts([f1]); stale = list(c2.values())[0]
    os.utime(stale, (time.time() - 9999, time.time() - 9999))
    d._sweep_stale_claims()
    chk("claim orfano di un run morto recuperato", f1.exists() and not stale.exists())

    c3 = d._claim_transcripts([f2]); d._mark_transcripts_processed(list(c3.values()))
    chk("giro riuscito -> .done", len(list((root / "pubblica" / "sessions").glob("*.done"))) == 1)

    dn = CD.CircleDragon.__new__(CD.CircleDragon)
    dn.monk, dn.mail = None, FakeMail()
    chk("senza registro non comprime nulla (fail-closed)",
        await dn._load_unprocessed_transcripts(10) == {})

    write_tx("ospite", "s-o")
    g4 = await d._load_unprocessed_transcripts(10)
    chk("box sconosciuta: raccolta ma isolata",
        "ospite" in g4 and await monk.get_memory_db_path("ospite") == "elder/ospite.db")

    m1 = WisdomMemory(os.path.join(TMP, "b1.db")); m2 = WisdomMemory(os.path.join(TMP, "b2.db"))
    a = d._get_muse_for_box("pubblica", m1)
    chk("una Muse Queen per box, riusata", a is d._get_muse_for_box("pubblica", m1))
    c = d._get_muse_for_box("pubblica", m2)
    chk("memoria cambiata -> Muse ricostruita", c is not a and c.elder_memory is m2)
    m1.close(); m2.close(); monk.close()


# ══ G — PRIMARIO DEL CONSUL (circle_smuggler_setup) ═══════════════════════════
# DA_FARE voce 115. Il ramo che decide il primario del Consul e' l'unico posto
# di questo file che si contraddiceva con se stesso a 20 righe di distanza:
# avvisava «PRIMARIO NON REGISTRATO» e poi lo registrava su DeepSeek con un
# `elif deepseek_key`. Qui non si controlla il testo del log ma la CATENA, che
# e' il fatto: rimettere la scorciatoia cambia la forma del paid_chain, e i
# controlli 2/3/4 diventano rossi. Il controllo 1 sta dalla parte opposta —
# vieta di "risolvere" il problema cancellando il primario del tutto.
_ENV_CONSUL_BASE = {
    "DEEPSEEK_API_KEY": "off", "MISTRAL_API_KEY": "off", "OPENROUTER_API_KEY": "off",
    "OPENAI_API_KEY": "off", "GEMINI_API_KEY": "off", "ANTHROPIC_API_KEY": "off",
    "KID_PREMIUM_MODEL": "gpt-4o-mini",
    # ⚠️ CONSUL_BACKUP_* NON sono le righe vere di .env.k2models, ed e' deliberato.
    # L'env vero ha `deepseek-v4-flash`/`deepseek` — lo STESSO modello del ripiego —
    # e con quel valore la catena del caso 115 e' identica con e senza scorciatoia:
    # 📏 misurato, `paid=['deepseek-v4-flash']` in entrambi i casi. I controlli sulla
    # FORMA della catena qui sotto sarebbero CIECHI alla mutazione M1. Qui sta invece
    # il default di codice (`CONSUL_OPENROUTER_MODEL`, llama via openrouter), distinto
    # da ogni altro tier: col ripiego rimesso il `paid_chain` diventa a due voci e M1
    # cade. Il controllo [4] rimette il valore VERO, apposta: e' il solo che copre la
    # collisione, e la copre solo con quello.
    "CONSUL_BACKUP_MODEL": "meta-llama/llama-3.3-70b-instruct",
    "CONSUL_BACKUP_PROVIDER": "openrouter",
    # queste due invece sono le righe vere di .env.k2models (`:116-121`)
    "CIRCLE_FALLBACK_1_MODEL": "deepseek-v4-pro", "CIRCLE_FALLBACK_1_PROVIDER": "deepseek",
    "CIRCLE_FALLBACK_2_MODEL": "mistral-large-latest", "CIRCLE_FALLBACK_2_PROVIDER": "mistral",
}
_ENV_CONSUL_TUTTE = list(_ENV_CONSUL_BASE) + [
    "CONSUL_API_KEY", "CONSUL_MODEL", "CONSUL_PROVIDER", "CONSUL_BASE_URL", "DEEPSEEK_STD_MODEL"]


def _consul_build(extra: dict):
    """build_smuggler() con env controllata; ritorna (paid, free, righe di log)."""
    import io, importlib, logging as _lg
    salvato = {k: os.environ.get(k) for k in _ENV_CONSUL_TUTTE}
    buf, root = io.StringIO(), _lg.getLogger()
    vecchi, liv = list(root.handlers), root.level
    try:
        for k in _ENV_CONSUL_TUTTE:
            os.environ.pop(k, None)
        os.environ.update(_ENV_CONSUL_BASE)
        os.environ.update(extra)
        h = _lg.StreamHandler(buf); h.setFormatter(_lg.Formatter("%(levelname)s|%(message)s"))
        for x in vecchi:
            root.removeHandler(x)
        root.addHandler(h); root.setLevel(_lg.INFO)
        _lg.disable(_lg.NOTSET)          # il banco spegne tutto in testa al file
        import circle_smuggler_setup as S
        importlib.reload(S)
        cfg = S.build_smuggler().roles.get("consul")
    finally:
        _lg.disable(_lg.CRITICAL)
        root.removeHandler(h)
        for x in vecchi:
            root.addHandler(x)
        root.setLevel(liv)
        for k, v in salvato.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
    paid = list(cfg.paid_chain) if cfg else []
    free = list(cfg.free_chain) if cfg else []
    return paid, free, buf.getvalue().splitlines()


async def suite_G():
    head("G", "Primario del Consul — voce 115 (circle_smuggler_setup)")

    # 1) env sana: la scorciatoia non c'entra, il primario dichiarato si registra
    #    e la catena e' quella di casa, 4 tier.
    paid, free, log = _consul_build({
        "CONSUL_API_KEY": "off", "CONSUL_MODEL": "command-r-08-2024",
        "CONSUL_PROVIDER": "cohere",
        "CONSUL_BASE_URL": "https://api.cohere.ai/compatibility/v1"})
    chk("env sana: primario dichiarato in testa", paid[:1] == ["command-r-08-2024"], str(paid))
    chk("env sana: catena a 4 tier", len(paid) + len(free) == 4, f"{paid}+{free}")
    chk("env sana: nessun avviso sul primario",
        not any("PRIMARIO NON REGISTRATO" in r for r in log))

    # 2) IL CASO DELLA VOCE 115 — chiave dedicata valorizzata, provider fuori da
    #    _PROVIDER_URLS, nessuna CONSUL_BASE_URL. Il primario deve SALTARE.
    #    Col vecchio `elif deepseek_key` qui compariva deepseek-v4-flash in testa.
    paid, free, log = _consul_build({
        "CONSUL_API_KEY": "off", "CONSUL_MODEL": "grok-3-mini", "CONSUL_PROVIDER": "xai"})
    chk("provider fuori mappa: niente scorciatoia DeepSeek nel paid_chain",
        not any("deepseek" in m for m in paid), str(paid))
    chk("provider fuori mappa: la catena parte dal BACKUP scelto",
        paid == ["meta-llama/llama-3.3-70b-instruct"], str(paid))
    chk("provider fuori mappa: il modello dichiarato non entra di straforo",
        "grok-3-mini" not in paid + free)
    chk("il tier che manca e' DICHIARATO, non scoperto a valle",
        any("PRIMARIO NON REGISTRATO" in r and r.startswith("WARNING") for r in log))
    chk("nessuna riga si contraddice ('Consul primary' non esiste qui)",
        not any("Consul primary:" in r for r in log))
    chk("la riga dice che la chiave C'E' ma e' inutilizzabile",
        any("CONSUL_API_KEY c'e'" in r for r in log))

    # 3) nessuna chiave dedicata: stesso esito, motivo diverso — e detto.
    paid, free, log = _consul_build({})
    chk("senza CONSUL_API_KEY: primario non registrato",
        not any("Consul primary:" in r for r in log))
    chk("senza CONSUL_API_KEY: il Consul resta in piedi sul BACKUP",
        paid == ["meta-llama/llama-3.3-70b-instruct"], str(paid))
    chk("senza CONSUL_API_KEY: il motivo giusto, non 'inutilizzabile'",
        any("nessuna CONSUL_API_KEY dedicata" in r for r in log))
    chk("senza chiave dedicata: la rete del Cerchio resta in coda",
        free == ["deepseek-v4-pro", "mistral-large-latest"], str(free))

    # 4) il BACKUP che coincide con un tier gia' in catena non sparisce in
    #    silenzio (quarto effetto della voce 115, quello che nessuna riga diceva).
    paid, free, log = _consul_build({
        "CONSUL_API_KEY": "off", "CONSUL_MODEL": "deepseek-v4-flash",
        "CONSUL_PROVIDER": "deepseek",
        "CONSUL_BACKUP_MODEL": "deepseek-v4-flash", "CONSUL_BACKUP_PROVIDER": "deepseek"})
    chk("BACKUP che coincide col primario: un tier solo, non due",
        paid == ["deepseek-v4-flash"], str(paid))
    chk("BACKUP scartato: dichiarato, non silenzioso",
        any("il BACKUP scelto" in r and r.startswith("WARNING") for r in log))


# ── runner ────────────────────────────────────────────────────────────────────
SUITES = {"A": suite_A, "B": suite_B, "C": suite_C, "D": suite_D, "E": suite_E,
          "F": suite_F, "G": suite_G}

async def main():
    solo = None
    if "--solo" in sys.argv:
        solo = sys.argv[sys.argv.index("--solo") + 1].upper()
    print("=" * 60)
    print("  Kingdom 2 — accettazione OFFLINE (nessuna chiave, nessuna rete)")
    print(f"  sandbox: {TMP}")
    print("=" * 60)
    t0 = time.monotonic()
    for letter, fn in SUITES.items():
        if solo and letter != solo:
            continue
        try:
            await fn()
        except Exception as e:
            _R.append((False, letter, f"suite {letter} interrotta", f"{type(e).__name__}: {e}"))
            print(f"  {RED}FAIL{RST}  suite {letter} interrotta: {type(e).__name__}: {e}")

    n_fail = sum(1 for ok, *_ in _R if not ok)
    print("\n" + "=" * 60)
    if n_fail == 0:
        print(f"  {GREEN}tutti i {len(_R)} controlli passati{RST}  ({time.monotonic()-t0:.1f}s)")
    else:
        print(f"  {RED}{n_fail} su {len(_R)} falliti{RST}  ({time.monotonic()-t0:.1f}s)")
        for ok, suite, name, detail in _R:
            if not ok:
                print(f"   {RED}FAIL{RST} [{suite}] {name}   {DIM}{detail}{RST}")
    print("=" * 60)
    return 1 if n_fail else 0

import shutil as _shutil


if __name__ == "__main__":
    _code = 1
    try:
        _code = asyncio.run(main())
    except SystemExit as _exit:
        _code = _exit.code
        raise
    finally:
        if _code in (None, 0):
            _shutil.rmtree(TMP)
        else:
            print(f"  (the run's files stay in {TMP})")
    sys.exit(_code)
