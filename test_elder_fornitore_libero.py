"""The Elder's provider is free: K2 does not ask for a Google key unless a slot names Google (dafare 270).

The King, 19/12/2026: K2 may need two keys to start, but it must not be Google by force.

What was wrong, measured on the tree before the change (build_smuggler(), no network, dummy keys):
  - every role on OpenAI and only OPENAI_API_KEY in the environment -> "Elder needs GEMINI_API_KEY". The check was a
    leftover: since 24/09 the Elder's premium slot takes the key of its own provider, and nothing else read that key;
  - the `elder_muse` slot (the Muse's Elder) was registered with provider "gemini" whatever the Elder's premium
    provider was: with an Elder on another provider it pointed at that provider's URL and model, looked for the
    Gemini key, and carried Google's thinking cap in the request body.

What this bench holds, offline and without keys:
  [1] an OpenAI-only K2 starts, and the Muse's Elder follows the Elder's premium slot (provider, model, rates,
      no Google body);
  [2] the every-day Gemini configuration is unchanged (provider, the default thinking cap, the default rates);
  [3] a premium slot whose provider has no key still stops the start, and the error names that provider's key;
  [4] a MUSE_ELDER_EXTRA_BODY_JSON written in the env is sent as it is, whatever the provider;
  [5] there is ONE builder. circle.py had an older one (build_circle_smuggler), reached by `python circle.py` and
      by a fallback in circle_dragon.py, with its own rules: it still asked for the Google key after the setup had
      stopped (found by Valkyrie's review). It is gone, and this section goes red if a second builder comes back.

Run:  python test_elder_fornitore_libero.py      (exit 1 if a check fails)
"""
import logging
import os
import sys

logging.disable(logging.CRITICAL)

ok = fail = 0


def chk(msg, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  ok   {msg}")
    else:
        fail += 1
        print(f"  FAIL {msg}  {extra}")


OPENAI_ONLY = {
    "OPENAI_API_KEY": "x",
    "KID_PREMIUM_MODEL": "gpt-4o", "KID_PREMIUM_PROVIDER": "openai",
    "KID_STANDARD_MODEL": "gpt-4o-mini", "KID_STANDARD_PROVIDER": "openai",
    "ELDER_PREMIUM_MODEL": "gpt-4o", "ELDER_PREMIUM_PROVIDER": "openai",
    "ELDER_STANDARD_MODEL": "gpt-4o-mini", "ELDER_STANDARD_PROVIDER": "openai",
    "ORACLE_PREMIUM_MODEL": "gpt-4o", "ORACLE_PREMIUM_PROVIDER": "openai",
    "ORACLE_STANDARD_MODEL": "gpt-4o-mini", "ORACLE_STANDARD_PROVIDER": "openai",
}
GEMINI_ELDER = dict(OPENAI_ONLY, **{
    "GEMINI_API_KEY": "x",
    "ELDER_PREMIUM_MODEL": "gemini-2.5-pro", "ELDER_PREMIUM_PROVIDER": "google",
    "ELDER_STANDARD_MODEL": "gemini-2.5-flash", "ELDER_STANDARD_PROVIDER": "gemini",
})
GOOGLE_CAP = {"extra_body": {"google": {"thinking_config": {"thinking_budget": 2048}}}}
MUSE = "gemini-2.5-pro-muse"          # the internal alias of the Muse's Elder model


def build(env):
    """A fresh build_smuggler() under exactly this environment: no key and no model line survives from outside."""
    for k in list(os.environ):
        if k.endswith(("_MODEL", "_PROVIDER", "_API_KEY", "_BASE_URL", "_RATE_IN", "_RATE_OUT", "_JSON",
                       "_BUDGET")) or k == "K2_GRADE":
            del os.environ[k]
    os.environ.update(env)
    for m in ("circle_smuggler_setup", "circle_smuggler"):
        sys.modules.pop(m, None)
    from circle_smuggler_setup import build_smuggler
    return build_smuggler()


def muse_row(sm):
    return [r for r in sm.chains() if r["role"] == "elder_muse" and r["registry_key"] == MUSE]


print("[1] Every role on OpenAI, one key, no Google key anywhere")
try:
    sm = build(dict(OPENAI_ONLY, ELDER_PREMIUM_RATE_IN="2.5", ELDER_PREMIUM_RATE_OUT="10"))
    err = ""
except Exception as e:                                   # the bench must say WHY, not crash
    sm, err = None, f"{type(e).__name__}: {e}"
chk("K2 builds without GEMINI_API_KEY", sm is not None, err)
chk("(the environment of this scenario really has no Google key)", "GEMINI_API_KEY" not in os.environ)
if sm is not None:
    spec = sm.models.get(MUSE)
    chk("the Muse's Elder is registered", spec is not None)
    chk("its provider is the Elder's premium provider", spec is not None and spec.provider == "openai",
        getattr(spec, "provider", None))
    chk("its model is the Elder's premium model", spec is not None and spec.api_model_id == "gpt-4o",
        getattr(spec, "api_model_id", None))
    chk("it carries no Google thinking cap", spec is not None and not spec.extra_body,
        getattr(spec, "extra_body", None))
    chk("its rates are the Elder's premium rates", spec is not None
        and spec.rates == {"input": 2.5, "output": 10.0}, getattr(spec, "rates", None))
    rows = muse_row(sm)
    chk("chains() shows it on openai, with its env slot",
        len(rows) == 1 and rows[0]["provider"] == "openai" and rows[0]["slot"] == "ELDER_PREMIUM_MODEL", rows)
    chk("the Elder itself runs on openai", {r["provider"] for r in sm.chains() if r["role"] == "elder"} == {"openai"})

print("[2] The every-day configuration: the Elder on Gemini — nothing changes")
sm = build(GEMINI_ELDER)
spec = sm.models.get(MUSE)
chk("the Muse's Elder is on gemini", spec is not None and spec.provider == "gemini", getattr(spec, "provider", None))
chk("with Google's default thinking cap", spec is not None and spec.extra_body == GOOGLE_CAP,
    getattr(spec, "extra_body", None))
chk("at the default rates", spec is not None and spec.rates == {"input": 1.25, "output": 5.0},
    getattr(spec, "rates", None))
chk("on the Elder's premium model", spec is not None and spec.api_model_id == "gemini-2.5-pro")

print("[3] A premium slot whose provider has no key still stops the start")
try:
    build(dict(OPENAI_ONLY, ELDER_PREMIUM_PROVIDER="mistral", ELDER_PREMIUM_MODEL="mistral-large-latest"))
    stopped, text = False, ""
except RuntimeError as e:
    stopped, text = True, str(e)
chk("the start stops", stopped)
chk("and the error names the key of THAT provider", "MISTRAL_API_KEY" in text and "GEMINI" not in text, text)

print("[4] A thinking cap written in the env is sent as it is, to any provider")
try:
    sm = build(dict(OPENAI_ONLY, MUSE_ELDER_EXTRA_BODY_JSON='{"reasoning_effort": "low"}'))
    spec, err = sm.models.get(MUSE), ""
except Exception as e:
    spec, err = None, f"{type(e).__name__}: {e}"
chk("the env value is the extra body", spec is not None and spec.extra_body == {"reasoning_effort": "low"},
    err or getattr(spec, "extra_body", None))

print("[5] One builder only")
import ast  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def builders(path):
    """Functions that build a Smuggler in this file: named build_*smuggler*, or that construct TheSmuggler()."""
    tree = ast.parse(open(os.path.join(HERE, path), encoding="utf-8").read())
    found = []
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            makes = any(isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) == "TheSmuggler"
                        for n in ast.walk(fn))
            if makes or ("build" in fn.name and "smuggler" in fn.name):
                found.append(fn.name)
    return sorted(found)


chk("circle_smuggler_setup.py builds the Smuggler", builders("circle_smuggler_setup.py") == ["build_smuggler"],
    builders("circle_smuggler_setup.py"))
chk("circle.py builds none", builders("circle.py") == [], builders("circle.py"))
chk("circle_dragon.py builds none", builders("circle_dragon.py") == [], builders("circle_dragon.py"))
for path in ("circle.py", "circle_dragon.py"):
    text = open(os.path.join(HERE, path), encoding="utf-8").read()
    calls = [n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Name) and n.id == "build_circle_smuggler"]
    chk(f"{path} does not call the old builder", not calls, len(calls))

print(f"\n{ok} ok, {fail} fail")
sys.exit(1 if fail else 0)
