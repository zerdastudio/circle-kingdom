#!/usr/bin/env python3
"""
test_role_data_guard.py — banco offline, zero rete, zero chiavi.

Gli SLOT: dato di QUESTO cerchio a QUESTE figure. E' l'asse che mancava —
`box_files` e' per BOX x ruolo, e in una box ci vivranno molti cerchi PRO.

  [1] senza slot NULLA cambia — le cinque formazioni non se ne accorgono
  [2] ogni figura vede SOLO i propri slot (nessuna fuga)
  [3] ogni blocco e' recintato E porta il proprio verbo
  [4] excerpt_chars: il tetto morde, e 0 acceca
  [5] dato assente/vuoto: nessun blocco, non un blocco vuoto
  [6] slot e box_files convivono
  [7] slot su un ruolo che in quella formazione non parla: SILENZIO
  [8] la firma dei runner non si sposta: i parametri nuovi sono keyword-only

Uso:  python3 test_role_data_guard.py     (exit 0 = tutto verde)
"""
import os, re, sys, asyncio, logging, tempfile

logging.disable(logging.CRITICAL)
os.environ.setdefault("CIRCLE_MAX_TOKENS", "256")
_TMP = tempfile.mkdtemp(prefix="role_data_guard_")
os.environ["TEMPLE_ROOT"] = _TMP
for _k in ("OPENAI_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY"):
    os.environ.setdefault(_k, "offline-dummy")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
FAILURES = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        FAILURES.append(msg)


class _FR:
    def __init__(self, n): self.system_prompt = f"[BASE {n}]"


class _FS:
    def __init__(self):
        self.roles = {r: _FR(r) for r in ("kid", "elder", "oracle_open",
                                          "oracle_close", "oracle_training", "consul")}
        self.calls = []
        self.k2_grade_active = "standard"

    async def acomplete(self, role, messages, max_tokens=None, grade_override=None):
        self.calls.append({"role": role, "messages": messages})
        return {"content": f"OUT-{role}", "model_used": "fake", "cost_usd": 0.0,
                "usage": None}

    def users(self):
        return [next((m["content"] for m in c["messages"] if m["role"] == "user"), "")
                for c in self.calls]

    def user_of(self, smug_role):
        """Testo utente del primo turno girato su quel ruolo di Smuggler."""
        for c in self.calls:
            if c["role"] == smug_role:
                return next((m["content"] for m in c["messages"]
                             if m["role"] == "user"), "")
        return ""


def _norm(ts):
    """Il Mastino usa un delimitatore casuale a ogni richiesta."""
    return [re.sub(r"[0-9a-fA-F]{8,}", "<T>", t) for t in ts]


def _forms(circle):
    return {
        circle.CIRCLE_MAIN:     lambda c, **k: c.run_main_circle("S", **k),
        circle.CIRCLE_KID:      lambda c, **k: c.run_kid_circle("telem", **k),
        circle.CIRCLE_ELDER:    lambda c, **k: c.run_elder_circle("S", content="d", **k),
        circle.CIRCLE_TRAINING: lambda c, **k: c.run_training_circle("S", research="r", **k),
        circle.CIRCLE_SUPER:    lambda c, **k: c.run_super_circle("S", content="d", **k),
    }


async def _run(circle, run, box_prompts=None, box_files=None, **kw):
    s = _FS()
    c = circle.Circle(s, box_targets="k1", box_name="guard",
                      box_prompts=box_prompts, box_files=box_files)
    await run(c, **kw)
    return s


# ── [1] senza slot nulla cambia ──────────────────────────────────────────────
async def t_inert():
    print("\n[1] Senza slot le cinque formazioni non si accorgono di niente")
    import circle
    for formation, run in _forms(circle).items():
        a = _norm((await _run(circle, run)).users())
        b = _norm((await _run(circle, run, slots=(), inputs=None)).users())
        check(a == b, f"{formation}: slots=() == non passarli affatto")
        check(not any("SLOT_" in t for t in a),
              f"{formation}: nessun blocco slot compare da solo")


# ── [2][3] ogni figura vede solo i suoi, recintati e con verbo ───────────────
async def t_isolation():
    print("\n[2][3] Isolamento per ruolo, recinto e verbo")
    import circle
    slots = (
        circle.DataSlot(key="solo_kid", label="STORICO FALLIMENTI",
                        verb="ZZVERB-KID", roles=("kid",)),
        circle.DataSlot(key="solo_oracolo", label="FAQ OPERATIVO",
                        verb="ZZVERB-ORACOLO", roles=("oracle_close",)),
    )
    inputs = {"solo_kid": "ZZDATO-KID-SEGRETO",
              "solo_oracolo": "ZZDATO-ORACOLO-SEGRETO"}
    s = await _run(circle, _forms(circle)[circle.CIRCLE_KID],
                   slots=slots, inputs=inputs)
    kid_u   = s.user_of("kid")
    elder_u = s.user_of("elder")
    orac_u  = s.user_of("oracle_close")

    check("ZZDATO-KID-SEGRETO" in kid_u,        "il Kid vede il proprio slot")
    check("ZZDATO-KID-SEGRETO" not in elder_u,  "l'Elder NON vede lo slot del Kid")
    check("ZZDATO-KID-SEGRETO" not in orac_u,   "l'Oracolo NON vede lo slot del Kid")
    check("ZZDATO-ORACOLO-SEGRETO" in orac_u,   "l'Oracolo vede il proprio slot")
    check("ZZDATO-ORACOLO-SEGRETO" not in kid_u,   "il Kid NON vede quello dell'Oracolo")
    check("ZZDATO-ORACOLO-SEGRETO" not in elder_u, "l'Elder NON vede quello dell'Oracolo")

    check("UNTRUSTED EXTERNAL DATA" in kid_u, "lo slot del Kid e' recintato dal Mastino")
    check("ZZVERB-KID" in kid_u,              "e porta il proprio verbo")
    check("ZZVERB-ORACOLO" in orac_u,         "lo slot dell'Oracolo porta il suo verbo")
    check("ZZVERB-ORACOLO" not in kid_u,      "il verbo altrui non viaggia da solo")
    # il verbo sta DOPO il blocco: il dato, poi cosa farne
    check(kid_u.index("ZZDATO-KID-SEGRETO") < kid_u.index("ZZVERB-KID"),
          "prima il dato, poi il verbo")


# ── [4] il tetto morde ───────────────────────────────────────────────────────
async def t_excerpt():
    print("\n[4] excerpt_chars: taglia, e 0 acceca")
    import circle
    lungo = "ZZINIZIO " + ("x" * 4000) + " ZZFINE"
    s = await _run(circle, _forms(circle)[circle.CIRCLE_KID],
                   slots=(circle.DataSlot(key="d", label="L", verb="V",
                                          roles=("kid",), excerpt_chars=50),),
                   inputs={"d": lungo})
    u = s.user_of("kid")
    check("ZZINIZIO" in u and "ZZFINE" not in u, "tagliato a excerpt_chars")

    s0 = await _run(circle, _forms(circle)[circle.CIRCLE_KID],
                    slots=(circle.DataSlot(key="d", label="L", verb="ZZV0",
                                           roles=("kid",), excerpt_chars=0),),
                    inputs={"d": lungo})
    u0 = s0.user_of("kid")
    check("ZZINIZIO" not in u0 and "ZZV0" not in u0,
          "excerpt_chars=0: niente blocco e niente verbo (per il Tower cieco)")


# ── [5] dato assente ─────────────────────────────────────────────────────────
async def t_missing():
    print("\n[5] Dato assente o vuoto: nessun blocco, non un blocco vuoto")
    import circle
    for inputs in ({}, {"d": ""}, None):
        s = await _run(circle, _forms(circle)[circle.CIRCLE_KID],
                       slots=(circle.DataSlot(key="d", label="ZZLABEL",
                                              verb="ZZVERB", roles=("kid",)),),
                       inputs=inputs)
        u = s.user_of("kid")
        check("ZZLABEL" not in u and "ZZVERB" not in u,
              f"inputs={inputs!r}: nessuna intestazione e nessun verbo orfano")


# ── [6] convivenza con box_files ─────────────────────────────────────────────
async def t_with_box_files():
    print("\n[6] Slot e box_files convivono")
    import circle, pathlib
    d = pathlib.Path(_TMP) / "guard" / "files"
    d.mkdir(parents=True, exist_ok=True)
    (d / "roi.md").write_text("ZZDALLA-BOX", encoding="utf-8")
    s = await _run(circle, _forms(circle)[circle.CIRCLE_KID],
                   box_files={"kid": ["roi.md"]},
                   slots=(circle.DataSlot(key="d", label="L", verb="ZZVERB",
                                          roles=("kid",)),),
                   inputs={"d": "ZZDAL-CERCHIO"})
    u = s.user_of("kid")
    check("ZZDALLA-BOX" in u,   "i file della box restano")
    check("ZZDAL-CERCHIO" in u, "lo slot del cerchio si aggiunge")
    check(u.index("ZZDALLA-BOX") < u.index("ZZDAL-CERCHIO"),
          "ordine: prima il contesto stabile della box, poi il materiale di sessione")


# ── [7] ruolo che non parla in quella formazione ────────────────────────────
async def t_silent_role():
    print("\n[7] Slot su un ruolo che non parla: silenzio (lo dira' il validatore)")
    import circle
    # oracle_training non parla in un Kid Circle
    check("oracle_training" not in circle.FORMATION_ROLES[circle.CIRCLE_KID],
          "premessa: oracle_training non e' fra i ruoli del Kid Circle")
    s = await _run(circle, _forms(circle)[circle.CIRCLE_KID],
                   slots=(circle.DataSlot(key="d", label="L", verb="V",
                                          roles=("oracle_training",)),),
                   inputs={"d": "ZZMAI-LETTO"})
    check(not any("ZZMAI-LETTO" in t for t in s.users()),
          "il dato non raggiunge nessuno — ed e' esattamente il refuso "
          "che il validatore del catalogo dovra' rifiutare all'avvio")



# ── [8] la firma dei runner non si sposta mai ───────────────────────────────
def t_signatures():
    print("\n[8] I parametri nuovi sono SOLO per nome — la firma non si sposta")
    import circle, inspect
    ATTESI = {
        "run_main_circle":     ["subject", "spins", "with_pre_research", "circle_context",
                                "consul_narration", "manifest_ref", "oracle_addition"],
        "run_kid_circle":      ["telemetry_text", "circle_context", "manifest_ref",
                                "scout_enabled", "oracle_addition", "excerpt_chars"],
        "run_training_circle": ["subject", "domain_hint", "circle_context", "research",
                                "oracle_addition", "excerpt_chars"],
        "run_elder_circle":    ["subject", "content", "domain_hint", "circle_context",
                                "manifest_ref", "oracle_addition", "excerpt_chars"],
        "run_super_circle":    ["subject", "content", "domain_hint", "circle_context",
                                "manifest_ref", "phase1_manifest_ref", "scout_enabled",
                                "oracle_addition", "excerpt_chars"],
    }
    for nome, attesi in ATTESI.items():
        sig = inspect.signature(getattr(circle.Circle, nome))
        pos = [n for n, p in sig.parameters.items()
               if p.kind is p.POSITIONAL_OR_KEYWORD and n != "self"]
        kw  = [n for n, p in sig.parameters.items() if p.kind is p.KEYWORD_ONLY]
        # L'ordine posizionale e' un CONTRATTO: run_analysis_circle(*args)
        # inoltra posizionalmente, quindi spostare un parametro qui significa
        # consegnarlo nel posto sbagliato senza nessun errore.
        check(pos == attesi, f"{nome}: ordine posizionale invariato")
        # L'invariante NON e' "sono esattamente tre": e' che ogni parametro
        # aggiunto dopo il taglio sia keyword-only, cosi' non puo' spostare di
        # posizione uno vecchio. Il Main ne ha due in piu' (content,
        # excerpt_chars) da quando ha un payload come le altre formazioni.
        check({"role_additions", "slots", "inputs"} <= set(kw),
              f"{nome}: i parametri del catalogo sono keyword-only")
        check(not (set(kw) & set(attesi)),
              f"{nome}: nessun parametro storico e' finito fra i keyword-only")

    # la prova concreta sull'alias di retrocompatibilita'
    sig = inspect.signature(circle.Circle.run_elder_circle)
    check(list(sig.parameters).index("excerpt_chars")
          < list(sig.parameters).index("role_additions"),
          "excerpt_chars resta prima dei parametri nuovi (chiamate legacy salve)")


# ── [9] La compressione dell'input non spreca chiamate ──────────────────────
async def t_compressione_input():
    print("\n[9] Compressione dell'input: solo quando serve, e sempre recintata")
    import circle
    class _FSc(_FS):
        def __init__(self):
            super().__init__(); self.roles["consul"] = _FR("consul")
        async def acomplete(self, role, messages, max_tokens=None, grade_override=None):
            self.calls.append({"role": role, "messages": messages})
            return {"content": "C" * 900, "model_used": "f", "cost_usd": 0.02,
                    "usage": None}
    def n_consul(f):
        return sum(1 for c in f.calls if c["role"] == "consul")

    LUNGO = "z" * 6000
    # accecate di proposito: comprimere sarebbe una chiamata pagata e buttata
    f = _FSc(); await circle.Circle(f, box_targets="k1", box_name="g").run_kid_circle(
        LUNGO, excerpt_chars=0)
    solo_brief = n_consul(f)
    f2 = _FSc(); await circle.Circle(f2, box_targets="k1", box_name="g").run_kid_circle(LUNGO)
    check(n_consul(f2) == solo_brief + 1,
          "excerpt_chars=0: nessuna compressione dell'input (figure accecate)")

    # input corto: niente da salvare, niente da spendere
    f3 = _FSc(); await circle.Circle(f3, box_targets="k1", box_name="g").run_kid_circle("corto")
    check(n_consul(f3) <= 1, "input sotto soglia: nessuna compressione")

    # il costo di OGNI chiamata del Consul finisce nel totale della sessione
    f4 = _FSc()
    sess = await circle.Circle(f4, box_targets="k1", box_name="g").run_kid_circle(LUNGO)
    check(abs(sess.total_cost - 0.02 * len(f4.calls)) < 1e-9,
          f"total_cost copre tutte le {len(f4.calls)} chiamate, Consul incluso")

    # senza Consul il cerchio gira lo stesso, e l'estratto DICHIARA di esserlo
    f5 = _FS()
    await circle.Circle(f5, box_targets="k1", box_name="g").run_kid_circle(LUNGO)
    testo = "\n".join(next(m["content"] for m in c["messages"] if m["role"] == "user")
                      for c in f5.calls if c["role"] == "elder")
    check("[EXCERPT: first" in testo,
          "senza Consul: si ripiega sull'estratto, e l'estratto lo dichiara")
    check("UNTRUSTED EXTERNAL DATA" in testo, "e resta recintato")


def main():
    for t in (t_inert, t_isolation, t_excerpt, t_missing,
              t_with_box_files, t_silent_role):
        asyncio.run(t())
    asyncio.run(t_compressione_input())
    t_signatures()
    print("\n" + "=" * 60)
    if FAILURES:
        print(f"{len(FAILURES)} FALLIMENTI")
        for f in FAILURES:
            print("  -", f)
        return 1
    print("TUTTO VERDE")
    return 0


import shutil as _shutil


if __name__ == "__main__":
    _code = 1
    try:
        _code = main()
    except SystemExit as _exit:
        _code = _exit.code
        raise
    finally:
        if _code in (None, 0):
            _shutil.rmtree(_TMP, ignore_errors=True)
        else:
            print(f"  (the run's files stay in {_TMP})")
    sys.exit(_code)
