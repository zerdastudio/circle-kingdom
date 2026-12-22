"""The order of a Main Circle, as the texts say it, is the order the engine runs (dafare 269).

Since 06/08 a Main Circle runs Oracle -> Elder -> Kid -> Oracle (circle.py, run_main_circle). On 19/12/2026 four
texts still said the old order, Kid before Elder: the `main` command's description in k2_commands.py (shown by the
CLI help and read by the Palace), two docstrings in circle_king.py, and k2_ops.md (read by a model).

This bench runs a Main Circle through the real engine with a stand-in model, takes the order of the calls, and
checks that each text names the figures in that order. Offline, no keys.

Run:  python test_main_ordine_dichiarato.py      (exit 1 if a check fails)
"""
import asyncio
import logging
import os
import re
import sys

logging.disable(logging.CRITICAL)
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


class _Role:
    def __init__(self, name):
        self.system_prompt = f"[BASE {name}]"


class _StandIn:
    def __init__(self):
        self.roles = {r: _Role(r) for r in ("kid", "elder", "oracle_open", "oracle_close", "oracle_training",
                                            "consul")}
        self.k2_grade_active = "standard"
        self.calls = []

    async def acomplete(self, role, messages, max_tokens=None, grade_override=None):
        self.calls.append(role)
        return {"content": f"OUT-{role}", "model_used": "stand-in", "cost_usd": 0.0, "usage": None}


def figures_in(text):
    """The figures a sentence names, in the order it names them."""
    return [m.group(0).lower() for m in re.finditer(r"oracle|elder|kid", text, re.I)]


print("[1] The order the engine runs")
import circle  # noqa: E402

model = _StandIn()
asyncio.run(circle.Circle(model, box_name="ordine").run_main_circle("S"))
RUN = [r.split("_")[0] for r in model.calls]             # oracle_open -> oracle, oracle_close -> oracle
chk("a Main Circle is four calls", len(RUN) == 4, RUN)
chk("in the order Oracle, Elder, Kid, Oracle", RUN == ["oracle", "elder", "kid", "oracle"], RUN)

print("[2] The texts that say it")
import k2_commands  # noqa: E402

desc = k2_commands.KINGDOM.by_name("main").princess_desc
chk("k2_commands: the description of `main`", figures_in(desc) == RUN, desc)

king = open(os.path.join(HERE, "circle_king.py"), encoding="utf-8").read()
lines = [ln for ln in king.splitlines() if "Main Circle" in ln and "(" in ln and re.search(r"Oracle.{1,3}(Elder|Kid)", ln)]
chk("circle_king.py: two lines spell the order of the Main Circle", len(lines) == 2, lines)
for ln in lines:
    inside = ln[ln.index("("):]
    chk(f"circle_king.py: «{inside.strip()[:44]}»", figures_in(inside)[:4] == RUN, inside)

ops = open(os.path.join(HERE, "k2_ops.md"), encoding="utf-8").read()
m = re.search(r"A full Main Circle:(.*?)\.", ops, re.S)
chk("k2_ops.md: the sentence on the full Main Circle is there", m is not None)
chk("k2_ops.md: it names the figures in the running order", m is not None and figures_in(m.group(1)) == RUN,
    m.group(1) if m else "")

print(f"\n{ok} ok, {fail} fail")
sys.exit(1 if fail else 0)
