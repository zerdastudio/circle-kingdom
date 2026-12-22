"""A slot with a model and no key is skipped, and the start says so: for EVERY slot (dafare 271, 272).

The rule of the Kingdom: a key you do not have stays empty, an empty key makes its slot skip, and the start declares
it. On 19/12/2026 Valkyrie's review of the public copy of K2 measured that two of the four skippable slots were
skipped without a word: the Kid's premium slot and its twin, the Oracle's standard slot. The Kid's standard slot and
the Elder's standard slot already said it.

What this bench holds, offline and without keys (build_smuggler(), dummy keys, the whole log captured):
  [1] the state of all six slots, listed by hand: four are skippable and each one names itself when it is skipped;
      two stop the start, and the error names the key that is missing;
  [2] with every key present, no slot says "skipped";
  [3] the Kid Circle's research default, as FOUR texts say it, is the one the engine has (dafare 272): the help of
      `circle_king.py kid`, the comment in k2_commands.py, and their two twins in circle.py (the comment above
      KID_SCOUT_DEFAULT and the docstring of run_kid_circle, found by Valkyrie's second review) said "off" while
      circle.KID_SCOUT_DEFAULT is on;
  [4] the Consul: the line that says it is not registered names every key that would have registered it
      (dafare 274: the backup's provider key, OpenRouter by default, was missing from the list), and the keys it
      names are the ones of the slots AS CONFIGURED (dafare 276: with the shared fallback line moved to another
      provider the line still named DeepSeek and Mistral, the defaults).

Run:  python test_slot_saltato_dichiarato.py      (exit 1 if a check fails)
"""
import logging
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ok = fail = 0


def chk(msg, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  ok   {msg}")
    else:
        fail += 1
        print(f"  FAIL {msg}  {extra}")


class _Catch(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


ALL_OPENAI = {
    "OPENAI_API_KEY": "x",
    "KID_PREMIUM_MODEL": "gpt-4o", "KID_PREMIUM_PROVIDER": "openai",
    "KID_STANDARD_MODEL": "gpt-4o-mini", "KID_STANDARD_PROVIDER": "openai",
    "ELDER_PREMIUM_MODEL": "gpt-4o", "ELDER_PREMIUM_PROVIDER": "openai",
    "ELDER_STANDARD_MODEL": "gpt-4o-mini", "ELDER_STANDARD_PROVIDER": "openai",
    "ORACLE_PREMIUM_MODEL": "gpt-4o", "ORACLE_PREMIUM_PROVIDER": "openai",
    "ORACLE_STANDARD_MODEL": "gpt-4o-mini", "ORACLE_STANDARD_PROVIDER": "openai",
}


def build(env):
    """A fresh build_smuggler() under exactly this environment. Returns (smuggler or None, error, log lines)."""
    for k in list(os.environ):
        if k.endswith(("_MODEL", "_PROVIDER", "_API_KEY", "_BASE_URL", "_RATE_IN", "_RATE_OUT", "_JSON",
                       "_BUDGET")) or k == "K2_GRADE":
            del os.environ[k]
    os.environ.update(env)
    for m in ("circle_smuggler_setup", "circle_smuggler"):
        sys.modules.pop(m, None)
    catch = _Catch()
    root = logging.getLogger()
    before = root.level
    root.addHandler(catch)
    root.setLevel(logging.DEBUG)
    try:
        from circle_smuggler_setup import build_smuggler
        return build_smuggler(), "", catch.lines
    except Exception as e:
        return None, f"{type(e).__name__}: {e}", catch.lines
    finally:
        root.removeHandler(catch)
        root.setLevel(before)


def skipped(lines, slot):
    return [x for x in lines if slot.lower() in x.lower() and "skipped" in x.lower()]


print("[1] The six slots, one by one: a model, no key")
# slot, the env that leaves ONLY that slot without a key, and what must happen. Listed by hand on purpose: a slot
# added to the builder without a line here is a slot nobody asked about.
SKIPPABLE = (
    ("Kid premium", {"K2_GRADE": "standard", "KID_PREMIUM_MODEL": "claude-sonnet-4-6",
                     "KID_PREMIUM_PROVIDER": "anthropic"}),
    ("Kid standard", {"KID_STANDARD_MODEL": "mistral-small-latest", "KID_STANDARD_PROVIDER": "mistral"}),
    ("Elder standard", {"ELDER_STANDARD_MODEL": "meta-llama/llama-4-maverick",
                        "ELDER_STANDARD_PROVIDER": "openrouter"}),
    ("Oracle standard", {"ORACLE_STANDARD_MODEL": "deepseek-v4-flash", "ORACLE_STANDARD_PROVIDER": "deepseek"}),
)
for slot, change in SKIPPABLE:
    sm, err, lines = build(dict(ALL_OPENAI, **change))
    chk(f"{slot} without its key: K2 still builds", sm is not None, err)
    said = skipped(lines, slot)
    chk(f"{slot} without its key: one line of the start names the slot and says it is skipped",
        len(said) == 1 and change[slot.upper().replace(" ", "_") + "_MODEL"] in said[0], said or lines[-3:])
    others = [s for s, _ in SKIPPABLE if s != slot and skipped(lines, s)]
    chk(f"{slot} without its key: no other slot is declared skipped", not others, others)

STOPPING = (
    ("Elder premium", {"ELDER_PREMIUM_MODEL": "gemini-2.5-pro", "ELDER_PREMIUM_PROVIDER": "gemini"},
     "GEMINI_API_KEY"),
    ("Oracle premium", {"ORACLE_PREMIUM_MODEL": "claude-opus-4-6", "ORACLE_PREMIUM_PROVIDER": "anthropic"},
     "ANTHROPIC_API_KEY"),
)
for slot, change, key in STOPPING:
    sm, err, lines = build(dict(ALL_OPENAI, **change))
    chk(f"{slot} without its key: the start stops", sm is None)
    chk(f"{slot} without its key: the error names {key}", key in err, err)

# the Oracle's standard slot has a default model (DeepSeek): with no line at all and no DeepSeek key it is skipped
# too, and it must say so
env = {k: v for k, v in ALL_OPENAI.items() if not k.startswith("ORACLE_STANDARD")}
sm, err, lines = build(env)
chk("Oracle standard left to its default, no DeepSeek key: K2 builds", sm is not None, err)
chk("Oracle standard left to its default, no DeepSeek key: declared skipped",
    len(skipped(lines, "Oracle standard")) == 1, skipped(lines, "Oracle standard"))

print("[2] Every key present: nobody is skipped")
sm, err, lines = build(ALL_OPENAI)
chk("K2 builds", sm is not None, err)
chk("no line of the start says 'skipped' for a slot",
    not [x for x in lines if "no key found" in x], [x for x in lines if "no key found" in x])

print("[3] The Kid Circle's research default, in the texts and in the engine")
os.environ.pop("KID_SCOUT_ENABLED", None)
sys.modules.pop("circle", None)
logging.disable(logging.CRITICAL)
import circle  # noqa: E402
import circle_king  # noqa: E402

engine = "on" if circle.KID_SCOUT_DEFAULT else "off"
chk("with no KID_SCOUT_ENABLED in the env, the engine's default is on", engine == "on", engine)
m = re.search(r"--scout\s+# force Scout on \(default: (\w+)", circle_king.cmd_kid.__doc__ or "")
chk("the help of `circle_king.py kid` says the same default", bool(m) and m.group(1) == engine,
    m.group(1) if m else "the line is gone")
src = open(os.path.join(HERE, "k2_commands.py"), encoding="utf-8").read()
m = re.search(r"omit = use KID_SCOUT_DEFAULT \((\w+)", src)
chk("the comment in k2_commands.py says the same default", bool(m) and m.group(1) == engine,
    m.group(1) if m else "the line is gone")
doc = " ".join((circle.Circle.run_kid_circle.__doc__ or "").split())
m = re.search(r"scout_enabled: passed straight through to T2's _elder_turn\. Defaults (\w+)", doc)
chk("the docstring of Circle.run_kid_circle says the same default", bool(m) and m.group(1).lower() == engine,
    m.group(1) if m else "the line is gone")
src = " ".join(open(os.path.join(HERE, "circle.py"), encoding="utf-8").read().split())
chk("the comment above KID_SCOUT_DEFAULT in circle.py no longer says it defaults off",
    not re.search(r"so it defaults OFF too", src) and "it is ON unless KID_SCOUT_ENABLED says otherwise" in src)
for value, expected in (("1", True), ("0", False), ("true", False), ("", False)):
    os.environ["KID_SCOUT_ENABLED"] = value
    sys.modules.pop("circle", None)
    import circle as _c
    chk(f"KID_SCOUT_ENABLED={value!r} gives {'on' if expected else 'off'} (only \"1\" is on, as the comment says)",
        _c.KID_SCOUT_DEFAULT is expected, _c.KID_SCOUT_DEFAULT)
os.environ.pop("KID_SCOUT_ENABLED", None)
sys.modules.pop("circle", None)

print("[4] The Consul: not registered is said with every key that would have registered it")
logging.disable(logging.NOTSET)
sm, err, lines = build(ALL_OPENAI)
said = [x for x in lines if "Consul NOT registered" in x]
chk("one OpenAI key only: the Consul is not registered, and one line says so",
    sm is not None and len(said) == 1 and not [r for r in sm.chains() if r["role"] == "consul"], err or said)
for key in ("CONSUL_API_KEY", "CONSUL_BACKUP_API_KEY", "OPENROUTER_API_KEY", "DEEPSEEK_API_KEY", "MISTRAL_API_KEY",
            "CIRCLE_FALLBACK_1_API_KEY", "CIRCLE_FALLBACK_2_API_KEY"):
    chk(f"that line names {key}", bool(said) and key in said[0], said[:1])
    sm, err, lines2 = build(dict(ALL_OPENAI, **{key: "x"}))
    registered = sm is not None and bool([r for r in sm.chains() if r["role"] == "consul"])
    if key == "CONSUL_BACKUP_API_KEY":
        chk("and CONSUL_BACKUP_API_KEY alone registers the Consul (on its backup)", registered, err)
    else:
        chk(f"and {key} alone registers the Consul", registered,
            err or [x for x in lines2 if "Consul" in x][:2])


def consul(sm):
    return sm is not None and bool([r for r in sm.chains() if r["role"] == "consul"])


# 20/12, Valkyrie's third review of the public copy (40f12326bbc4, D3): the Consul also runs on the shared fallback
# line, whatever provider the env puts there, and on a backup moved to another provider. The line must name the
# keys of the slots as they are configured. Listed by hand: what is moved, the key the line must name now, and the
# default key it must stop naming.
MOVED = (
    ("fallback line 1 on Gemini",
     {"CIRCLE_FALLBACK_1_MODEL": "gemini-2.5-flash", "CIRCLE_FALLBACK_1_PROVIDER": "gemini"},
     "GEMINI_API_KEY", "DEEPSEEK_API_KEY"),
    ("fallback line 2 on Gemini, written with the alias google",
     {"CIRCLE_FALLBACK_2_MODEL": "gemini-2.5-flash", "CIRCLE_FALLBACK_2_PROVIDER": "google"},
     "GEMINI_API_KEY", "MISTRAL_API_KEY"),
    ("Consul backup on Groq",
     {"CONSUL_BACKUP_MODEL": "llama-3.3-70b-versatile", "CONSUL_BACKUP_PROVIDER": "groq"},
     "GROQ_API_KEY", "OPENROUTER_API_KEY"),
    # the alias on the backup too: the two slots read the provider in two places of the line, and a bench that
    # puts the alias on one only does not see the other (Valkyrie's fourth review, 7d8a526748b7, C4)
    ("Consul backup on Gemini, written with the alias google",
     {"CONSUL_BACKUP_MODEL": "gemini-2.5-flash", "CONSUL_BACKUP_PROVIDER": "google"},
     "GEMINI_API_KEY", "OPENROUTER_API_KEY"),
)
for what, change, named, gone in MOVED:
    sm, err, lines = build(dict(ALL_OPENAI, **change))
    said = [x for x in lines if "Consul NOT registered" in x]
    chk(f"{what}, no key for it: the Consul is not registered, and one line says so",
        sm is not None and len(said) == 1 and not consul(sm), err or said)
    chk(f"{what}: that line names {named}", bool(said) and named in said[0], said[:1])
    chk(f"{what}: that line no longer names {gone}", bool(said) and gone not in said[0], said[:1])
    chk(f"{what}: that line never names GOOGLE_API_KEY (an alias has no key of its own)",
        bool(said) and "GOOGLE_API_KEY" not in said[0], said[:1])
    sm, err, _ = build(dict(ALL_OPENAI, **change, **{named: "x"}))
    chk(f"{what}: {named} alone registers the Consul", consul(sm), err)
    sm, err, _ = build(dict(ALL_OPENAI, **change, **{gone: "x"}))
    chk(f"{what}: {gone} alone does not register it any more", sm is not None and not consul(sm), err)

# A slot whose provider is not in the map of the providers, and has no URL of its own, is skipped whatever key is
# there: the line must not name a key that registers nothing (same review, N2). With the URL, it names it.
UNKNOWN = {"CONSUL_BACKUP_MODEL": "grok-4", "CONSUL_BACKUP_PROVIDER": "xai"}
sm, err, lines = build(dict(ALL_OPENAI, **UNKNOWN, XAI_API_KEY="x"))
said = [x for x in lines if "Consul NOT registered" in x]
chk("Consul backup on a provider with no URL, its key present: the Consul is not registered",
    sm is not None and len(said) == 1 and not consul(sm), err or said)
chk("and the line does not name XAI_API_KEY: that key alone registers nothing",
    bool(said) and "XAI_API_KEY" not in said[0], said[:1])
WITH_URL = dict(UNKNOWN, CONSUL_BACKUP_BASE_URL="https://api.x.ai/v1")
sm, err, lines = build(dict(ALL_OPENAI, **WITH_URL))
said = [x for x in lines if "Consul NOT registered" in x]
chk("the same backup with its own URL and no key: now the line names XAI_API_KEY",
    bool(said) and "XAI_API_KEY" in said[0] and not consul(sm), said[:1])
sm, err, _ = build(dict(ALL_OPENAI, **WITH_URL, XAI_API_KEY="x"))
chk("and XAI_API_KEY alone registers the Consul", consul(sm), err)

sm, err, lines = build(dict(ALL_OPENAI, CIRCLE_FALLBACK_1_MODEL="gpt-4o-mini", CIRCLE_FALLBACK_1_PROVIDER="openai"))
chk("fallback line 1 on OpenAI, the OpenAI key only: the Consul IS registered, on that line",
    consul(sm) and not [x for x in lines if "Consul NOT registered" in x], err)

print(f"\n{ok} ok, {fail} failed")
sys.exit(1 if fail else 0)
