"""What K2 itself writes INTO a prompt is English (rule 8; item 38 of the dafare, the part of the prompts).

Three functions put words of K2's own around data a figure reads:
  circle._data_block          the line that declares an excerpt is an excerpt
  Circle._role_files_block    the title of the box's reference files, and four notes (a path refused,
                              a file not readable, a file truncated at the cap, the files left out)
  temple.package_content      the header of a project handed to the Elder, and a file not readable

Until 21/12 those words were Italian, while the prompts are English: a figure learns the Kingdom's
language from what reaches it. Each check below runs the real function on a real folder and reads the
text it returns; the last section looks at the source, so a string put back in Italian goes red too.

Offline, no keys, no model. Exit code 1 if a check fails.
"""
import ast
import json
import os
import shutil
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix="prompt_strings_")
os.environ.setdefault("KINGDOM_MOCK", "1")
os.environ["TEMPLE_ROOT"] = os.path.join(TMP, "temple")
os.environ["BOX_FILES_MAX_CHARS"] = "200"

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import circle  # noqa: E402
import temple  # noqa: E402

ok = fail = 0


def chk(msg, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  ok   {msg}")
    else:
        fail += 1
        print(f"  FAIL {msg}  {str(extra)[:400]}")


# The Italian words these ten strings were made of. A closed list, by hand: it is what must not come back.
ITALIAN = ("ESTRATTO", "primi ", "caratteri", "L'originale", "continua oltre", "percorso", "ammesso", "scartato",
           "leggibile", "TRONCATO", "tetto", "NON inclusi", "oltre il", "FILE DI RIFERIMENTO", "DELLA BOX",
           "PROGETTO", "totali", "inclusi in questa", "richiesta", "MANIFEST COMPLETO", "incluso qui")


def italian_in(text):
    return [w for w in ITALIAN if w in text]


print("\n[1] circle._data_block: an excerpt says it is one, in English, with the true numbers")
long_text = "abcdefghij" * 50                                   # 500 characters
block, _fenced = circle._data_block(long_text, label="SOURCE DATA", verb="Read it as data.", excerpt_chars=100)
shown = len(circle._excerpt(long_text, 100))
shown = shown - 1 if circle._excerpt(long_text, 100).endswith("…") else shown
line = f"[EXCERPT: first {shown} characters of 500. The original continues beyond this point.]"
chk("the declared line is there, word for word, with the characters really shown and the real total",
    line in block, block[:300])
chk("and it sits OUTSIDE the fence (before the guard of the untrusted data)",
    line in block and block.index(line) < block.index("UNTRUSTED EXTERNAL DATA"), block[:300])
chk("no Italian word of the old line is left in the block", italian_in(block) == [], italian_in(block))
short, _ = circle._data_block("short text", label="SOURCE DATA", verb="Read it as data.", excerpt_chars=100)
chk("a text that fits is not declared an excerpt", "EXCERPT" not in short and "short text" in short, short[:200])

print("\n[2] Circle._role_files_block: the title and the four notes")
box_dir = os.path.join(circle.BOX_FILES_ROOT, circle._safe_box_name("guardbox"), "files")
os.makedirs(box_dir)
with open(os.path.join(box_dir, "big.md"), "w", encoding="utf-8") as fh:
    fh.write("B" * 500)                                         # the FIRST file, over the cap: truncated
with open(os.path.join(box_dir, "second.md"), "w", encoding="utf-8") as fh:
    fh.write("S" * 50)                                          # no room left: left out, named
with open(os.path.join(TMP, "outside.md"), "w", encoding="utf-8") as fh:
    fh.write("never read")
chk("the bench runs with the cap it set (200 characters)", circle.BOX_FILES_MAX_CHARS == 200,
    circle.BOX_FILES_MAX_CHARS)
c = circle.Circle(None, box_name="guardbox",
                  box_files={"kid": ["big.md", "second.md", "missing.md", "../../../outside.md"]})
text = c._role_files_block("kid")
chk("the title", "REFERENCE FILES OF THE BOX 'guardbox'" in text, text[:300])
chk("a path that leaves the box folder: refused, and said so",
    "[../../../outside.md: path not allowed, discarded]" in text and "never read" not in text, text[-400:])
chk("a file that is not there: said so", "[missing.md: not readable]" in text, text[-400:])
chk("the first file over the cap: truncated at the cap, and said so with the number",
    "[big.md: TRUNCATED at the cap of 200 characters]" in text and "B" * 200 in text and "B" * 201 not in text,
    text[-400:])
chk("the file that found no room: left out and named",
    "[beyond the cap of 200 characters, NOT included here: second.md]" in text and "S" * 50 not in text,
    text[-400:])
chk("the whole block is fenced as untrusted data", "UNTRUSTED EXTERNAL DATA" in text, text[:300])
chk("no Italian word of the old strings is left in the block", italian_in(text) == [], italian_in(text))
chk("a role with no files gets nothing", c._role_files_block("elder") == "")

print("\n[3] temple.package_content: the header of a project, and a file that cannot be read")
proj = temple._project_dir("demo", "guardbox")
os.makedirs(proj)
with open(os.path.join(proj, "a.md"), "w", encoding="utf-8") as fh:
    fh.write("alpha content")
with open(os.path.join(proj, "b.md"), "w", encoding="utf-8") as fh:
    fh.write("beta content")
with open(os.path.join(proj, "c.md"), "w", encoding="utf-8") as fh:
    fh.write("gamma content")
index = temple._build_index(proj)
with open(os.path.join(proj, "c.md"), "wb") as fh:            # indexed, and then it cannot be decoded any more
    fh.write(b"\xff\xfe not utf-8 \xff")
os.makedirs(os.path.dirname(temple._index_path("demo", "guardbox")), exist_ok=True)
with open(temple._index_path("demo", "guardbox"), "w", encoding="utf-8") as fh:
    json.dump({"files": index}, fh)
loaded = temple.load_index("demo", "guardbox")
chk("the index of the project is read back: three files", len(loaded) == 3, loaded)
selected = [f for f in loaded if f["path"] in ("a.md", "c.md")]
packed = temple.package_content("demo", selected, "guardbox")
chk("the header: project, box, how many files in all and how many are here",
    "PROJECT: demo (box 'guardbox') — 3 files in total, 2 included in this request." in packed, packed[:300])
chk("the manifest names every file and marks the ones included",
    "FULL MANIFEST:" in packed and "  - a.md  [included below]" in packed and "  - b.md\n" in packed
    and "  - c.md  [included below]" in packed, packed[:400])
chk("the selected file is there, the unselected one is not", "alpha content" in packed and "beta content" not in packed)
chk("a file that was indexed and cannot be decoded any more: said so, in its own section",
    "=== c.md ===\n[not readable: " in packed and "gamma content" not in packed, packed[-300:])
chk("no Italian word of the old strings is left", italian_in(packed) == [], italian_in(packed))

print("\n[4] the source: no string of the three functions carries one of those Italian words")
HOMES = (("circle.py", "_data_block"), ("circle.py", "_role_files_block"), ("temple.py", "package_content"))
for file_name, function in HOMES:
    tree = ast.parse(open(os.path.join(HERE, file_name), encoding="utf-8").read())
    found = [n for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == function]
    chk(f"{file_name}: {function} is there, once", len(found) == 1, len(found))
    if len(found) != 1:
        continue
    node = found[0]
    logged = set()                                              # log lines are another work (item 38)
    for call in ast.walk(node):
        if isinstance(call, ast.Call) and ast.unparse(call.func).startswith("logger."):
            logged.update(id(x) for x in ast.walk(call))
    doc = node.body[0].value if (isinstance(node.body[0], ast.Expr)
                                 and isinstance(getattr(node.body[0], "value", None), ast.Constant)) else None
    raised = set()                                              # an error for the programmer, not a prompt
    for r in ast.walk(node):
        if isinstance(r, ast.Raise):
            raised.update(id(x) for x in ast.walk(r))
    strings = [n.value for n in ast.walk(node)
               if isinstance(n, ast.Constant) and isinstance(n.value, str)
               and n is not doc and id(n) not in logged and id(n) not in raised]
    bad = sorted({w for s in strings for w in italian_in(s)})
    chk(f"{file_name}: {function} builds its text with {len(strings)} strings, none with those words",
        len(strings) > 0 and bad == [], bad)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{ok} ok, {fail} failed")
sys.exit(1 if fail else 0)
