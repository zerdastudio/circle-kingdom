#!/usr/bin/env python3
"""
test_consul_brief_anchor.py — banco offline, zero rete, zero chiavi.

Il brief di chiusura del Consul (_consul_brief_close) SOSTITUISCE le parole vere
di Kid ed Elder per la figura che chiude, che poi emette un ordine reale. E' una
delle TRE compressioni del Consul; le altre due (_consul_compress_input,
_consul_compress_scout) prependono gia' l'intent anchor, cioe' la regola che
vieta di parafrasare via numeri, error code e soglie — la firma del guasto su
cui una contraddizione fra fonti spesso si regge. Questo brief era l'unico che
passava un messaggio `user` NUDO: riceveva il prompt base (mandate 1) ma non
l'anchor, proprio nel percorso che l'anchor stesso indica come quello dove conta
di piu' ("Kid Circle briefing the Oracle").

  [1] il brief passa un turno SYSTEM (base + anchor), non un `user` nudo
  [2] il contenuto dell'anchor e' dentro quel system
  [3] il prompt base del Consul c'e' ancora, una volta sola (niente raddoppio)
  [4] il testo da comprimere (context) e' comunque arrivato

Nota sulla teeth: il controllo [1] e' ROSSO sul codice pre-fix, perche' li'
messages[0] era role=user. E' la prova negativa incorporata.

LA FINTA E' FEDELE, non comoda. `acomplete` del Cerchio antepone il prompt base
del ruolo SOLO se messages[0] non e' gia' un system (circle_smuggler.py:856):
e' esattamente la regola su cui il fix poggia per non raddoppiare il base, e una
finta che non la riproduce non puo' verificarla — sul codice pre-fix il base
mancava dai messages perche' la finta non lo iniettava, non perche' fosse
davvero assente. Qui la finta esegue la regola vera e registra DUE liste: `raw`
(cio' che circle.py ha passato — su cui [1] tiene i denti) e `eff` (cio' che il
modello vedrebbe davvero — su cui [2] e [3] diventano una verifica end-to-end
del raddoppio, non solo di cosa costruisce consul_compress_messages). Anche la
FIRMA e' allineata a quella vera (schema/tools/max_tokens/grade_override).

Uso:  python3 test_consul_brief_anchor.py     (exit 0 = tutto verde)
"""
import os, sys, shutil, asyncio, logging, tempfile

logging.disable(logging.CRITICAL)
os.environ.setdefault("CIRCLE_MAX_TOKENS", "256")
_TMP = tempfile.mkdtemp(prefix="consul_brief_anchor_")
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
    def __init__(self, n):
        self.system_prompt = f"[BASE {n}]"


class _FS:
    """Smuggler finto: registra ogni chiamata, cosi' si ispezionano i messages."""
    def __init__(self):
        self.roles = {r: _FR(r) for r in ("kid", "elder", "oracle_close", "consul")}
        self.calls = []
        self.k2_grade_active = "standard"

    async def acomplete(self, role, messages, schema=None, tools=None,
                        max_tokens: int = 1024, grade_override=None):
        raw = list(messages)
        # Stessa identica regola di circle_smuggler.acomplete (riga 856):
        # il base entra SOLO se il primo turno non e' gia' un system.
        cfg = self.roles.get(role)
        eff = list(raw)
        if cfg and getattr(cfg, "system_prompt", None) and \
           not (eff and eff[0].get("role") == "system"):
            eff = [{"role": "system", "content": cfg.system_prompt}] + eff
        self.calls.append({"role": role, "raw": raw, "eff": eff})
        return {"content": f"OUT-{role}", "model_used": "fake", "cost_usd": 0.0,
                "usage": None}


class _T:
    """Turno finto da comprimere: solo cio' che _consul_brief_close legge."""
    def __init__(self, header, output, turn_number):
        self.header = header
        self.output = output
        self.turn_number = turn_number


def main():
    import circle

    c = circle.Circle(_FS(), box_targets="k1", box_name="kingdom")

    # Due turni sopra soglia per-turno, cosi' il context non e' banale.
    turns = [
        _T("THE KID'S ANALYSIS",      "K" * 300, 1),
        _T("THE ELDER'S ENRICHMENT",  "E" * 300, 2),
    ]
    asyncio.run(c._consul_brief_close("REFLECTION review", turns))

    consul_calls = [k for k in c.smug.calls if k["role"] == "consul"]
    check(len(consul_calls) == 1, "una sola chiamata al Consul per un brief")
    raw = consul_calls[-1]["raw"] if consul_calls else []
    eff = consul_calls[-1]["eff"] if consul_calls else []

    print("\n[1] turno system, non user nudo (ROSSO sul codice pre-fix)")
    # Sul RAW: e' cio' che circle.py ha passato. Sull'effettivo il system c'e'
    # comunque, iniettato dalla finta — li' il controllo non avrebbe denti.
    is_sys = bool(raw) and raw[0].get("role") == "system"
    check(is_sys, "[1] messages[0] passato da circle.py e' un turno 'system'")

    sysmsg = eff[0]["content"] if eff and eff[0].get("role") == "system" else ""

    print("\n[2] l'anchor e' nel system che il modello vede davvero")
    # Per RIFERIMENTO all'oggetto risolto, non a una frase: regge anche se il
    # file viene rinominato e scatta il ripiego, e non si rompe se la prosa
    # dell'anchor cambia.
    check(bool(circle._CONSUL_INTENT_ANCHOR) and
          circle._CONSUL_INTENT_ANCHOR in sysmsg,
          "[2] _CONSUL_INTENT_ANCHOR e' contenuto nel system del brief")

    print("\n[3] il prompt base del Consul c'e', una volta sola (end-to-end)")
    check(sysmsg.count("[BASE consul]") == 1,
          "[3] il base del Consul compare esattamente una volta (nessun raddoppio)")
    check(sum(1 for m in eff if m.get("role") == "system") == 1,
          "[3] un solo turno 'system' in tutta la chiamata")

    print("\n[4] il materiale da comprimere e' arrivato")
    user_turns = [m for m in eff if m.get("role") == "user"]
    joined = "\n".join(m.get("content", "") for m in user_turns)
    check("THE KID'S ANALYSIS" in joined and "THE ELDER'S ENRICHMENT" in joined,
          "[4] i due turni da comprimere sono nel messaggio user")
    check("CORE TENSION" in joined,
          "[4] l'istruzione di formato (CORE TENSION) e' preservata")

    print()
    if FAILURES:
        print(f"ROSSO — {len(FAILURES)} controlli falliti:")
        for f in FAILURES:
            print("   -", f)
        sys.exit(1)
    print("VERDE — brief di chiusura cablato all'intent anchor come i due gemelli.")
    shutil.rmtree(_TMP, ignore_errors=True)
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit as exc:
        if exc.code is not None and exc.code != 0:
            print(f"  (the run's files stay in {_TMP})")
        raise
    except BaseException:
        print(f"  (the run's files stay in {_TMP})")
        raise
