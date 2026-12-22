#!/usr/bin/env python3
"""
test_memoria_coseno.py — Il passo 1 fa davvero cio' che promette?

Tutto OFFLINE, zero chiavi, zero rete. L'embedder e' finto e CONTATO: se la
migrazione chiamasse un'API, il contatore lo direbbe.

Si prova la PREMESSA, non il meccanismo:
  - la metrica e' coseno DAVVERO (vettori noti, distanza attesa a mano)
  - un DB VECCHIO (L2 + colonne ausiliarie + senza timbro) si migra
  - la migrazione e' gratis, idempotente e non fatale
  - il timbro dice il vero, e quando non sa TACE invece di inventare
"""
import asyncio, math, os, sqlite3, struct, sys, tempfile
import sqlite_vec

CHIAMATE = {"embed": 0}
ESITI = []


def check(ok, testo, extra=""):
    ESITI.append(bool(ok))
    print(f"  {'ok  ' if ok else 'FAIL'} {testo}" + (f"   [{extra}]" if extra else ""))


import elder_memory as em

D = em.EMBEDDING_DIM


def f32(v): return struct.pack(f"{len(v)}f", *v)
def unit(i):
    v = [0.0] * D; v[i] = 1.0; return v
def scaled(i, s):
    v = [0.0] * D; v[i] = s; return v


def finto(text, task_type="RETRIEVAL_DOCUMENT"):
    """Embedder finto a DUE argomenti: la stessa forma che usa test_k2_offline."""
    CHIAMATE["embed"] += 1
    h = abs(hash(text))
    v = [0.0] * D
    v[h % D] = 1.0
    return v


em._embed_sync = finto


def apri(path):
    c = sqlite3.connect(path)
    c.enable_load_extension(True); sqlite_vec.load(c); c.enable_load_extension(False)
    c.row_factory = sqlite3.Row
    return c


def colonne(conn, tabella):
    return [r[1] for r in conn.execute(f"PRAGMA table_info({tabella})")]


# ═══════════════════════════════════════════════════════════════════════════
def t1_metrica_su_db_nuovo():
    print("\n[1] Su un DB nuovo la metrica e' COSENO, non L2")
    p = tempfile.mktemp(suffix=".db")
    mem = em.WisdomMemory(p)
    sql = mem.conn.execute(
        "SELECT sql FROM sqlite_master WHERE name='vec_wisdom'").fetchone()[0]
    check("distance_metric=cosine" in sql.replace(" ", ""),
          "vec_wisdom dichiara distance_metric=cosine")

    for pid, v in (("ortogonale", unit(1)), ("identico", unit(0)),
                   ("stessa_direzione_norma5", scaled(0, 5.0))):
        mem.conn.execute("""INSERT INTO wisdom_patterns
            (id,pattern_text,domain_tag,epistemic_status,confidence_score,embedding)
            VALUES (?,?,?,?,?,?)""",
            [pid, pid, "cross_domain", "ACTIVE", 0.9, f32(v)])
    mem.conn.commit()
    d = {r["id"]: r["distance"] for r in mem.conn.execute(
        """SELECT v.id, v.distance FROM vec_wisdom v
           WHERE v.embedding MATCH ? AND v.k = 5""", [f32(unit(0))])}

    check(abs(d["ortogonale"] - 1.0) < 1e-4,
          "due unitari ortogonali distano 1.0 (su L2 sarebbero 1.4142)",
          f"{d['ortogonale']:.6f}")
    check(abs(d["stessa_direzione_norma5"]) < 1e-4,
          "un vettore allineato ma di norma 5 dista 0: la norma non conta piu'",
          f"{d['stessa_direzione_norma5']:.6f}")
    check(all(0.0 <= 1 - x <= 1.0 for x in d.values()),
          "la rilevanza mostrata (1 - distanza) non e' piu' negativa",
          ", ".join(f"{1-x:+.2f}" for x in d.values()))
    mem.close(); os.unlink(p)


# ═══════════════════════════════════════════════════════════════════════════
def t2_db_vecchio_si_migra():
    print("\n[2] Un DB VECCHIO (L2, colonne ausiliarie, senza timbro) si migra")
    p = tempfile.mktemp(suffix=".db")
    c = apri(p)
    # lo schema di PRIMA, ricostruito a mano: nessun distance_metric,
    # domain_tag/epistemic_status ausiliarie ('+'), nessuna colonna di timbro
    c.executescript(f"""
        CREATE TABLE wisdom_patterns (
            id TEXT PRIMARY KEY, pattern_text TEXT NOT NULL,
            domain_tag TEXT NOT NULL, epistemic_status TEXT DEFAULT 'QUARANTINE',
            confidence_score REAL DEFAULT 0.3, confirmation_count INTEGER DEFAULT 1,
            certified_for_ai INTEGER DEFAULT 0, supersedes_id TEXT,
            source_session_id TEXT, created_at TEXT, last_validated_at TEXT,
            embedding BLOB NOT NULL) STRICT;
        CREATE VIRTUAL TABLE vec_wisdom USING vec0(
            id TEXT PRIMARY KEY, embedding float[{D}],
            +domain_tag TEXT, +epistemic_status TEXT);
    """)
    for i in range(7):
        c.execute("""INSERT INTO wisdom_patterns
            (id,pattern_text,domain_tag,epistemic_status,confidence_score,embedding)
            VALUES (?,?,?,?,?,?)""",
            [f"v{i}", f"vecchio {i}", "cross_domain", "ACTIVE", 0.9, f32(unit(i))])
        c.execute("INSERT INTO vec_wisdom(id,embedding,domain_tag,epistemic_status)"
                  " VALUES (?,?,?,?)", [f"v{i}", f32(unit(i)), "cross_domain", "ACTIVE"])
    c.commit(); c.close()

    CHIAMATE["embed"] = 0
    mem = em.WisdomMemory(p)                     # <- qui deve migrare
    check(CHIAMATE["embed"] == 0,
          "la migrazione non ha chiamato NESSUNA API di embedding",
          f"chiamate={CHIAMATE['embed']}")

    sql = mem.conn.execute(
        "SELECT sql FROM sqlite_master WHERE name='vec_wisdom'").fetchone()[0]
    check("distance_metric=cosine" in sql.replace(" ", ""),
          "vec_wisdom ora dichiara il coseno")
    check("+domain_tag" not in sql, "le colonne ausiliarie sono diventate metadata")
    n = mem.conn.execute("SELECT COUNT(*) c FROM vec_wisdom").fetchone()["c"]
    check(n == 7, "tutti i 7 vettori sono stati reindicizzati, nessuno perso", f"n={n}")

    d = mem.conn.execute("""SELECT v.distance FROM vec_wisdom v
        WHERE v.embedding MATCH ? AND v.k=1""", [f32(unit(3))]).fetchone()["distance"]
    check(abs(d) < 1e-4, "dopo la migrazione la ricerca funziona e usa il coseno",
          f"{d:.6f}")

    cols = colonne(mem.conn, "wisdom_patterns")
    check("embed_model" in cols and "embed_dims" in cols,
          "IL PUNTO CRITICO: un DB preesistente riceve le colonne del timbro",
          f"presenti: {[x for x in cols if x.startswith('embed')] or 'NESSUNA'}")

    # e il percorso di scrittura vero deve funzionare su questo DB migrato
    try:
        asyncio.run(mem.add_pattern("nuovo", "corpo nuovo", em.Domain.CROSS_DOMAIN,
                                    certified=True))
        ok, err = True, ""
    except Exception as e:
        ok, err = False, repr(e)
    check(ok, "add_pattern funziona sul DB migrato (non solo su uno nuovo)", err)
    mem.close(); os.unlink(p)


# ═══════════════════════════════════════════════════════════════════════════
def t3_idempotente_e_non_fatale():
    print("\n[3] Rifarla non fa danno; e un DB che non si migra non muore")
    p = tempfile.mktemp(suffix=".db")
    mem = em.WisdomMemory(p)
    asyncio.run(mem.add_pattern("a", "alfa", em.Domain.CROSS_DOMAIN, certified=True))
    mem.close()
    for giro in (2, 3):
        m = em.WisdomMemory(p)
        n = m.conn.execute("SELECT COUNT(*) c FROM vec_wisdom").fetchone()["c"]
        check(n == 1, f"apertura n.{giro}: nessun duplicato in vec_wisdom", f"n={n}")
        m.close()
    os.unlink(p)


# ═══════════════════════════════════════════════════════════════════════════
def t4_il_timbro_non_mente():
    print("\n[4] Il timbro dice il vero, e quando non sa TACE")
    p = tempfile.mktemp(suffix=".db")
    mem = em.WisdomMemory(p)
    asyncio.run(mem.add_pattern("f", "da embedder finto", em.Domain.CROSS_DOMAIN,
                                certified=True))
    r = mem.conn.execute(
        "SELECT embed_model, embed_dims FROM wisdom_patterns WHERE id='f'").fetchone()
    check(r["embed_model"] is None,
          "vettore da embedder finto: timbro VUOTO, non inventato",
          f"embed_model={r['embed_model']!r}")
    check(r["embed_dims"] == D,
          "le dimensioni invece si sanno sempre: sono len(vettore)",
          f"embed_dims={r['embed_dims']}")

    # ora un vettore che DICHIARA il suo produttore
    def finto_timbrato(text, task_type="RETRIEVAL_DOCUMENT"):
        return em._mark(finto(text, task_type), "gemini:models/gemini-embedding-001")
    salva = em._embed_sync
    em._embed_sync = finto_timbrato
    asyncio.run(mem.add_pattern("t", "da embedder timbrato", em.Domain.CROSS_DOMAIN,
                                certified=True))
    em._embed_sync = salva
    r = mem.conn.execute(
        "SELECT embed_model FROM wisdom_patterns WHERE id='t'").fetchone()
    check(r["embed_model"] == "gemini:models/gemini-embedding-001",
          "vettore timbrato: il modello finisce in tabella tale e quale",
          f"{r['embed_model']!r}")

    misti = mem.conn.execute("""SELECT COUNT(DISTINCT COALESCE(embed_model,'?')) n
                                FROM wisdom_patterns""").fetchone()["n"]
    check(misti == 2, "un DB misto e' finalmente DIAGNOSTICABILE con una query",
          f"modelli distinti: {misti}")
    mem.close(); os.unlink(p)


# ═══════════════════════════════════════════════════════════════════════════
def t5_il_tetto_muto():
    print("\n[5] Il tetto a 50 di OVERFETCH_K: chiedere 100 restituisce 100?")
    p = tempfile.mktemp(suffix=".db")
    mem = em.WisdomMemory(p)

    async def carica():
        for i in range(120):
            await mem.add_pattern(f"p{i}", f"pattern {i}", em.Domain.CROSS_DOMAIN,
                                  certified=True)
        return await mem.retrieve("pattern 3", em.Domain.CROSS_DOMAIN,
                                  top_k=100, max_distance=99.0)
    got = asyncio.run(carica())
    check(len(got) == 100,
          "retrieve(top_k=100) su 120 pattern ne restituisce 100",
          f"ottenuti {len(got)} — OVERFETCH_K={em.OVERFETCH_K}")
    mem.close(); os.unlink(p)


# ═══════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("=" * 70)
    print("PASSO 1 — metrica coseno + timbro. Verifica offline, zero chiavi.")
    print("=" * 70)
    for t in (t1_metrica_su_db_nuovo, t2_db_vecchio_si_migra,
              t3_idempotente_e_non_fatale, t4_il_timbro_non_mente, t5_il_tetto_muto):
        try:
            t()
        except Exception as e:
            import traceback; traceback.print_exc()
            check(False, f"{t.__name__} e' morto: {e!r}")
    print("\n" + "=" * 70)
    ko = ESITI.count(False)
    print(f"{len(ESITI)} controlli — {'TUTTO VERDE' if not ko else f'{ko} FALLIMENTI'}")
    sys.exit(1 if ko else 0)
