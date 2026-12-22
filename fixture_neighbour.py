"""fixture_neighbour.py — the neighbouring kingdom, as a test fixture.

Where this code comes from, Circle Kingdom has a neighbour: a second kingdom, `k1`, with a command set
of its own, a circle of K2's catalogue that reads its failure reports (`k1_tower`), and the box
`kingdom`, which may command it. None of that is in this repository.

Some benches measure things that need a neighbour to be measured against. The first one is the rule of
the bridge: THE OTHER END IS NEVER A KINGDOM (test_ponte_k2.py). A rule like that cannot be measured
with no kingdom in sight. So the neighbour is rebuilt here, as small as the checks need it:

  - a command set `k1` with two commands, `note` and `job`, whose default mailbox is `kingdom_mail`;
  - one catalogue entry, `k1_tower`: Elder formation, box `kingdom`, target `k1`, a trigger with a
    cooldown of 900 seconds, two figures allowed to stop the circle;
  - the target `k1` in the seed of the box `kingdom`.

Importing this module installs the three of them IN THE CURRENT PROCESS ONLY. A bench imports it after it
has set its environment and before it builds anything of K2. With this file deleted, K2 knows no kingdom
but itself.

While a bench runs, the neighbour is the DEFAULT kingdom, as it is where this code comes from: its mailbox
resolves with no variable at all, and that is the case the bridge has to be safe against. It is also the
reason this file must never reach the program itself. No module of Circle Kingdom imports it, and the
program that makes this repository checks it: an import of this file from a module would put it among
the modules reached from the entry points, and the copy would not come out.
"""
import atexit
import os
import shutil
import sys
import tempfile

import circle
import circle_monk
import circle_pro
import kingdom_manifest

K1_TOWER_COOLDOWN_S = 900.0
BATCH, BATCH_VERBATIM, ACTIVITY = "k1_failures", "k1_failures_verbatim", "k1_activity"   # the names of its inputs

_COMMAND_SET = '''\
from kingdom_manifest import Command, Kingdom, Risk


def _text(kind):
    def build(args, trust_paths=False):
        return {"type": kind, "text": " ".join(str(a) for a in args)} if args else None
    return build


KINGDOM = Kingdom(
    key="k1", label="The neighbouring kingdom (a fixture)",
    commands=[Command(name=n, verb=n, build=_text(n), risk=Risk.SAFE, usage=n + " <text>") for n in ("note", "job")],
    mail_dir_env="KINGDOM_MAIL_DIR", mail_dir_default="kingdom_mail", default=True,
    source_env_var="K1_ENV_FILE")
'''

# The two figures allowed to stop the circle are TAUGHT the Guardian's marker, the third is not: permission
# and instruction land together (the rule the catalogue checks on the resolved texts).
_STOP = (" If the batch you were given is empty, or is not a failure batch at all, do not analyse it: answer "
         "with the single line `SUBSTANCE: ABSENT` and one sentence saying what is missing. Write in English.")
_ELDER = ("This is an addition to your opening analysis, not a replacement. You are reading a batch of failures "
          "archived by the neighbouring kingdom. Read it as an archive, not as a feed: what recurs outweighs "
          "what happened once." + _STOP)
_KID = ("This is an addition to your critique, not a replacement. You have the same batch the Elder read: check "
        "his reading against it, entry by entry, and name what he skipped." + _STOP)
_ORACLE = ("This is an addition to your closing, not a replacement. You did not see the batch: judge the Elder's "
           "reading against the Kid's verification, and decide. Write in English.")


def install():
    """Put the neighbour in place. Safe to call twice: the second call changes nothing."""
    if "k1_tower" in circle_pro.CATALOGO:
        return
    folder = tempfile.mkdtemp(prefix="fixture_neighbour_")
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    with open(os.path.join(folder, "k1_commands.py"), "w", encoding="utf-8") as fh:
        fh.write(_COMMAND_SET)
    sys.path.append(folder)
    kingdom_manifest.COMMAND_SETS["k1"] = "k1_commands"
    kingdom_manifest.SHARED._table["k1"] = "k1_commands"       # the shared registry copied the table at import
    circle_monk._DEFAULT_REUNIONS["kingdom"]["targets"] = "k1"
    circle_pro.K1_TOWER_COOLDOWN_S = K1_TOWER_COOLDOWN_S
    spec = circle_pro.CircleSpec(
        key="k1_tower", label="The neighbour's failure reports (a fixture)", formation=circle.CIRCLE_ELDER,
        box="kingdom", manifest_ref="k1", commands=("job", "note"), excerpt_chars=0,
        trigger_source="pyramid", trigger_batch=1, trigger_cooldown=K1_TOWER_COOLDOWN_S, trigger_max_wait=0.0,
        attivita_key=ACTIVITY, convoca_guardia=("elder_open", "kid"),
        subject="The neighbour's failure batch — triage", payload_obbligatorio=True,
        # a spec names a file per role, and these three do not exist: each role runs on the fallback above
        prompts={"elder_open": ("fixture_elder_tower.md", _ELDER), "kid": ("fixture_kid_tower.md", _KID),
                 "oracle_close": ("fixture_oracle_tower.md", _ORACLE)},
        input_parts=(circle_pro.InputPart(key=BATCH, header="═══ THE NEIGHBOUR'S FAILURE BATCH ═══",
                                          required=True),),
        slots=(circle.DataSlot(key=BATCH_VERBATIM,
                               label="THE NEIGHBOUR'S FAILURE BATCH (verbatim — what the Elder read)",
                               verb=circle.VERB_FOLLOWS, roles=("kid",), excerpt_chars=8000),),
    )
    rest = dict(circle_pro.CATALOGO)
    circle_pro.CATALOGO.clear()
    circle_pro.CATALOGO.update({"k1_tower": spec, **rest})


install()
