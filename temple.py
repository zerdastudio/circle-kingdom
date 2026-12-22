"""
temple.py — The Temple: collects, indexes and chooses the files of a project
for the musebox "code".

It is not a circle. It is not an AI. It is a deterministic warehouse, outside the
Circle — exactly as requested: no LLM call in here, ever.

LEXICON: "musebox" here always means the CONTAINER (circle_monk.py,
table `reunions`, folder data2/museboxes/<box>/), never the "Muse Queen"
of muse.py, which is the council that compresses the transcripts. The Temple has
nothing to do with the Muse Queen: it works on the files of a box, not
on the memory of the Elder. Full lexicon note in muse.py.
Three steps, each one callable on its own:

  1. sync_project()     — filtered copy (excludes binaries/generated dirs) from
                           a real source folder into
                           data2/museboxes/code/files/<project>/, and
                           rebuilds the light index (_index.json).
  2. select_relevant_files() — "on-demand fishing": given a request in
                           natural language, scores the files
                           of the index by relevance (path + first lines)
                           and chooses a subset of them within a budget of
                           characters — without ever reading/executing the
                           content of the files as code, only as text.
  3. package_content()   — concatenates the chosen files with headers
                           "=== path/file.py ===", ready for
                           run_elder_circle(content=...).

ask() chains 2+3 in a single call: it is what circle_king.py
calls for "temple ask".

SECURITY:
  - sync_project() reads from a TRUSTED source path (same principle
    as k2_commands._read_data_file(trust_paths=True): whoever launches the CLI from a
    terminal is already a trusted caller — there is no confinement of the
    source).
  - The project name, instead, is NOT trusted in the same way (it could come
    from free text in the future) — sanitized with the same pattern as
    CircleDragon._safe_box_dirname before becoming a folder name
    under data2/museboxes/code/files/, to avoid path traversal.
  - Files are always read as text (never eval/exec/import) and are
    never written into the original source folder — read-only
    on the real project, like the Elder Circle itself.
"""
from __future__ import annotations

import os
import re
import sys
# The single table of K2's paths. A module with no dependencies: importing it
# cannot break anything, and it is what lets preflight.py and the
# benches read the SAME fallbacks that this file uses.
from circle_paths import circle_path
import json
import time
import logging
from pathlib import Path
from dataclasses import dataclass, field

logger = logging.getLogger("Kingdom2.Temple")

TEMPLE_ROOT = Path(circle_path("TEMPLE_ROOT"))

# ── deterministic exclude defaults (override per-call, not just via env) ──
DEFAULT_EXCLUDE_DIRS = {
    "node_modules", ".git", "__pycache__", ".venv", "venv", "env",
    "dist", "build", ".next", "target", ".idea", ".vscode",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "coverage",
    ".terraform", "vendor",
}
DEFAULT_EXCLUDE_EXT = {
    # binari / compilati
    ".pyc", ".pyo", ".so", ".dll", ".dylib", ".exe", ".o", ".a", ".class", ".jar",
    # media
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".svg",
    ".mp3", ".mp4", ".mov", ".avi", ".wav", ".woff", ".woff2", ".ttf", ".eot",
    # archives / binary data / lock files (noise, not "code")
    ".zip", ".tar", ".gz", ".rar", ".7z", ".pdf",
    ".db", ".sqlite", ".sqlite3",
}
DEFAULT_MAX_FILE_KB = int(os.environ.get("TEMPLE_MAX_FILE_KB", "300"))
DEFAULT_TOP_N        = int(os.environ.get("TEMPLE_TOP_N", "20"))
DEFAULT_MAX_CHARS    = int(os.environ.get("TEMPLE_MAX_CHARS", "600000"))  # ~150k tokens estimate, wide margin under 1M
DEFAULT_BOX          = os.environ.get("TEMPLE_DEFAULT_BOX", "code")

_STOPWORDS = {
    "il","lo","la","i","gli","le","di","del","della","dei","delle","un","una",
    "e","o","che","con","per","in","su","da","a","al","allo","alla","non",
    "come","questo","questa","questi","queste","the","a","an","of","to","in",
    "and","or","for","on","with","is","are","this","that",
}


def _safe_name(name: str) -> str:
    """Same pattern as CircleDragon._safe_box_dirname — never trust a
    box/project name as a path component (no '..', '/', leading
    dot)."""
    n = re.sub(r"[^A-Za-z0-9_-]", "_", (name or "").strip())
    n = n.strip("._") or "default"
    return n[:80]


def _project_dir(project: str, box: str = DEFAULT_BOX) -> Path:
    """data2/museboxes/{box}/files/{project}/ — same folder convention
    already used for the transcripts (data2/museboxes/{box}/sessions/),
    so the Temple works for any musebox, not just 'code'. The
    default box='code' exists only for compatibility with the calls already
    written before this generalization."""
    return TEMPLE_ROOT / _safe_name(box) / "files" / _safe_name(project)


def _index_path(project: str, box: str = DEFAULT_BOX) -> Path:
    return _project_dir(project, box) / "_index.json"


# ── 1. SYNC ──────────────────────────────────────────────────────────────

def sync_project(
    source: str,
    project: str,
    box: str = DEFAULT_BOX,
    max_file_kb: int = DEFAULT_MAX_FILE_KB,
    exclude_dirs: set | None = None,
    exclude_ext: set | None = None,
) -> dict:
    """
    Deterministic, filtered copy of `source` into
    data2/museboxes/<box>/files/<project>/, then rebuilds the index.
    `box` exists for any musebox (not just 'code') — same
    folder convention already used for the session transcripts.

    `source` is a trusted path (local CLI) — no confinement on the
    location of the source folder itself, same principle as
    _read_data_file(trust_paths=True) in k2_commands.py. `project` and `box`
    are sanitized before becoming folder names.

    Symlinks ALWAYS excluded (files and directories) — even inside a "trusted"
    source folder a symlink can point outside the project (e.g. to
    system files, or to another unexpected folder); following it
    would materialize that content inside the Temple without anyone
    having explicitly decided it.

    Atomic construction: everything is written into a temporary folder and
    only at the end swapped in place of the old one with os.replace()
    (rename, atomic on the same filesystem). A crash/interrupt halfway through a sync
    leaves the old folder intact (or none, on the first sync) — never a
    half-built folder with _index.json missing or out of sync. Any
    .tmp-*/.stale-* folders left by a previously interrupted sync
    are cleaned up at the start of the next call.

    The index (path, size, preview) is built in the same pass
    that already reads each file for the copy — there is no second full
    round over the files just to extract the first lines, and the preview is
    read in streaming (a few lines), never the whole file in RAM for that.
    The actual copy uses shutil.copy2 (byte-for-byte) instead of
    decoding and rewriting as a string.
    """
    import shutil

    src = Path(source)
    if not src.is_dir():
        raise FileNotFoundError(f"Cartella sorgente non trovata: {source}")

    exclude_dirs = exclude_dirs if exclude_dirs is not None else DEFAULT_EXCLUDE_DIRS
    exclude_ext  = exclude_ext  if exclude_ext  is not None else DEFAULT_EXCLUDE_EXT
    max_bytes    = max_file_kb * 1024

    dest = _project_dir(project, box)
    dest.parent.mkdir(parents=True, exist_ok=True)

    # Clean up leftovers of previously interrupted syncs (same project)
    for leftover in dest.parent.glob(f"{dest.name}.tmp-*"):
        shutil.rmtree(leftover, ignore_errors=True)
    for leftover in dest.parent.glob(f"{dest.name}.stale-*"):
        shutil.rmtree(leftover, ignore_errors=True)

    dest_tmp = dest.parent / f"{dest.name}.tmp-{os.getpid()}-{int(time.time()*1000)}"
    dest_tmp.mkdir(parents=True)

    copied = skipped_size = skipped_ext = skipped_binary = skipped_symlink = 0
    index_entries: list[dict] = []
    _DIR_WHITELIST_HIDDEN = {".github"}  # included on purpose: CI/workflow is often relevant

    try:
        for root, dirs, files in os.walk(src, followlinks=False):
            def _keep_dir(d: str) -> bool:
                if (Path(root) / d).is_symlink():
                    return False
                if d in exclude_dirs:
                    return False
                if d.startswith(".") and d not in _DIR_WHITELIST_HIDDEN:
                    return False
                return True
            dirs[:] = [d for d in dirs if _keep_dir(d)]

            for fname in files:
                fpath = Path(root) / fname
                rel   = fpath.relative_to(src)

                if fpath.is_symlink():
                    skipped_symlink += 1
                    continue
                if fpath.suffix.lower() in exclude_ext:
                    skipped_ext += 1
                    continue
                try:
                    size = fpath.stat().st_size
                except OSError:
                    continue
                if size > max_bytes:
                    skipped_size += 1
                    continue

                # Streaming: reads line by line, stops after 3 non-empty
                # lines — never the whole file in memory just for the preview.
                # A decoding error anywhere in the file makes it be treated as
                # binary and skipped (same behavior as before, only
                # without keeping all the content in RAM in the meantime).
                preview_lines: list[str] = []
                try:
                    with open(fpath, "r", encoding="utf-8") as fh:
                        for line in fh:
                            s = line.strip()
                            if s and len(preview_lines) < 3:
                                preview_lines.append(s)
                except (UnicodeDecodeError, OSError):
                    skipped_binary += 1
                    continue

                out_path = dest_tmp / rel
                out_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(fpath, out_path)  # raw copy, no string round-trip
                copied += 1
                index_entries.append({
                    "path": rel.as_posix(),
                    "size": size,
                    "preview": " | ".join(preview_lines)[:240],
                })

        index_entries.sort(key=lambda e: e["path"])
        (dest_tmp / "_index.json").write_text(
            json.dumps({"project": project, "source": str(src), "synced_at": time.time(),
                        "files": index_entries}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        # Atomic swap: moves the old dest out of the way (if there is one), then the new one
        # into its place, then cleans up the old one. Each single os.replace is
        # atomic; in the brief instant between the two replaces 'dest' may be missing
        # but a half-built version never exists.
        if dest.exists():
            stale = dest.parent / f"{dest.name}.stale-{int(time.time()*1000)}"
            os.replace(dest, stale)
            os.replace(dest_tmp, dest)
            shutil.rmtree(stale, ignore_errors=True)
        else:
            os.replace(dest_tmp, dest)
    except Exception:
        shutil.rmtree(dest_tmp, ignore_errors=True)
        raise

    summary = {
        "project": project, "box": box, "dest": str(dest), "copied": copied,
        "skipped_ext": skipped_ext, "skipped_size": skipped_size,
        "skipped_binary": skipped_binary, "skipped_symlink": skipped_symlink,
        "indexed": len(index_entries),
    }
    logger.info(f"[TEMPLE] sync '{project}': {summary}")
    return summary


def _build_index(project_dir: Path) -> list[dict]:
    """Rebuilds the index from an already synced folder, without doing
    a new sync — useful only if _index.json needs to be regenerated by hand.
    sync_project() NO LONGER calls it (it builds the index inline in the
    same pass that already reads the files, to avoid reading them twice);
    this stays as a standalone utility, with the same reading in
    streaming (a few lines, not the whole file)."""
    entries = []
    for fpath in sorted(project_dir.rglob("*")):
        if fpath.is_dir() or fpath.name == "_index.json" or fpath.is_symlink():
            continue
        rel = fpath.relative_to(project_dir).as_posix()
        preview_lines: list[str] = []
        try:
            with open(fpath, "r", encoding="utf-8") as fh:
                for line in fh:
                    s = line.strip()
                    if s and len(preview_lines) < 3:
                        preview_lines.append(s)
        except (UnicodeDecodeError, OSError):
            continue
        entries.append({
            "path": rel,
            "size": fpath.stat().st_size,
            "preview": " | ".join(preview_lines)[:240],
        })
    return entries


def load_index(project: str, box: str = DEFAULT_BOX) -> list[dict]:
    p = _index_path(project, box)
    if not p.exists():
        raise FileNotFoundError(
            f"Nessun indice per il progetto '{project}' nella box '{box}' — "
            f"esegui prima 'temple sync {project} <cartella_sorgente> --box {box}'."
        )
    return json.loads(p.read_text(encoding="utf-8")).get("files", [])


# ── 2. SELECT (pesca on demand) ─────────────────────────────────────────

def _split_identifier(word: str) -> list[str]:
    """Splits a snake_case / kebab-case / camelCase into the pieces that
    make it up — e.g. 'check_password', 'check-password' and 'checkPassword'
    all produce ['check', 'Password']. It must be called on text with the
    case STILL original (before lower()), otherwise the camelCase
    boundaries are already lost.

    It is needed because the name of functions/variables is the strongest
    relevance signal in a code file, and it is almost always a compound — without
    this, the switch to exact-token matching (fix of LOG-01) loses the
    match between the word 'password' of a request and the identifier
    'check_password' in the file, which with the old substring
    comparison was found instead (even if for the wrong reason)."""
    parts = re.split(r"[_\-]+", word)
    sub = []
    for p in parts:
        sub.extend(re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z0-9]+", p))
    return sub


def _extract_tokens(text: str) -> list[str]:
    """Extracts the words (case preserved), then splits them by
    snake_case/camelCase, then lowercases everything — both the whole compound and its
    pieces become tokens. So 'controllo password' (request in
    prose) and 'check_password'/'checkPassword' (identifier in the code)
    share the token 'password', but 'app' no longer matches 'mapping'
    (there is no snake_case/camelCase boundary inside 'mapping' that
    isolates a sub-word 'app' — that is exactly the original bug)."""
    raw_words = re.findall(r"[a-zA-Z0-9_\-]+", text)
    tokens = []
    for w in raw_words:
        tokens.append(w.lower())
        tokens.extend(s.lower() for s in _split_identifier(w))
    return tokens


def _tokenize(text: str) -> list[str]:
    return [t for t in _extract_tokens(text) if t not in _STOPWORDS and len(t) > 2]


def _path_tokens(path: str) -> set:
    """Tokens of a path: same extraction with a split on snake_case/
    kebab-case/camelCase (useful for paths like 'user-auth/checkPassword.py'),
    no stopword filter — file names are not prose, 'src' or 'api'
    remain valid signals even if short in the 'natural' sense."""
    return set(t for t in _extract_tokens(path) if len(t) > 2)


def select_relevant_files(
    project: str,
    request_text: str,
    box: str = DEFAULT_BOX,
    top_n: int = DEFAULT_TOP_N,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> list[dict]:
    """
    Deterministic scoring (no LLM): for each file of the index,
    intersect the tokens of the request with the tokens of the path (high weight — the
    file name is the strongest signal) and the tokens of the preview (medium
    weight). Sorts by descending score, then truncates by top_n and by
    character budget estimated on the real size of the selected files.

    Match by exact TOKEN, not by substring: 'app' must not match
    'mapping.py' just because 'app' appears inside 'mapping' as a sequence
    of letters — path and preview are tokenized exactly like the
    request and compared by equality, not by containment.

    Files with a zero score never get in, even under the budget — avoids
    filling the space with irrelevant files just because there is still room.
    EXCEPTION (small boxes): if the WHOLE project fits in max_chars, everything is
    taken and the scoring does not run at all — see the comment in the
    body. The scoring path applies only to projects that exceed
    the budget.
    """
    files = load_index(project, box)

    # SMALL BOXES — if the WHOLE project fits in the budget, everything is taken and
    # the scoring is skipped. The rule "score 0 never gets in" is right at
    # 2000 files, harmful at 8: measured on the real project, 4 requests out of 6
    # had the right file OUTSIDE the package because of signals the index does not
    # have (no stemming, request/code synonymy, preview of 240
    # chars). When the whole project fits in the budget anyway, selecting
    # can only LOSE the right file, never gain anything. With a
    # fleet of 30-50 small museboxes this is the NORMAL path, not the
    # edge case; the scoring path stays for the projects that the
    # budget does not contain (e.g. the box 'code').
    #   - Ignores top_n ON PURPOSE: without scoring there is no
    #     criterion to choose which files to cut, and the real cap is
    #     max_chars (which stays adjustable per call: --max-chars).
    #   - It also covers the tail case of an empty query or one of only stopwords: if
    #     everything fits in the budget, the question is not needed to choose.
    #   - size is in bytes (st_size), the budget in characters: with UTF-8 the
    #     characters are <= the bytes, so the comparison is conservative —
    #     same estimate that the scoring path already uses.
    total_size = sum(int(f.get("size", 0) or 0) for f in files)
    if files and total_size <= max_chars:
        logger.info(
            f"[TEMPLE] select '{project}' (box '{box}'): progetto intero nel "
            f"budget ({total_size} <= {max_chars} char) — presi tutti i "
            f"{len(files)} file, punteggio saltato"
        )
        return list(files)

    tokens = set(_tokenize(request_text))
    if not tokens:
        return []

    scored = []
    for f in files:
        path_tokens    = _path_tokens(f["path"])
        preview_tokens = set(_tokenize(f.get("preview", "")))
        score = 3 * len(tokens & path_tokens) + 1 * len(tokens & preview_tokens)
        if score > 0:
            scored.append((score, f))

    scored.sort(key=lambda sf: sf[0], reverse=True)

    selected, total_chars = [], 0
    for score, f in scored[:top_n]:
        if total_chars + f["size"] > max_chars and selected:
            break  # do not cut in half if we already have at least one file
        selected.append(f)
        total_chars += f["size"]

    logger.info(
        f"[TEMPLE] select '{project}' (box '{box}'): {len(scored)} candidati con score>0, "
        f"{len(selected)} scelti (~{total_chars} char)"
    )
    return selected


# ── 3. PACKAGE ───────────────────────────────────────────────────────────

def package_content(project: str, selected: list[dict], box: str = DEFAULT_BOX) -> str:
    """Concatenates the chosen files with headers '=== path ===', preceded by a
    COMPLETE manifest of the file names of the project (also the unselected
    ones) — so the Elder knows that other files exist, and does not mistake
    the subset for the whole project."""
    all_files  = load_index(project, box)
    proj_dir   = _project_dir(project, box)
    selected_paths = {f["path"] for f in selected}

    manifest_lines = [f"  - {f['path']}" + ("  [included below]" if f["path"] in selected_paths else "")
                       for f in all_files]
    parts = [
        f"PROJECT: {project} (box '{box}') — {len(all_files)} files in total, {len(selected)} included in this request.",
        "FULL MANIFEST:",
        "\n".join(manifest_lines),
    ]

    for f in selected:
        fpath = proj_dir / f["path"]
        try:
            text = fpath.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError) as e:
            text = f"[not readable: {e}]"
        parts.append(f"=== {f['path']} ===\n{text}")

    return "\n\n".join(parts)


def ask(
    project: str,
    request_text: str,
    box: str = DEFAULT_BOX,
    top_n: int = DEFAULT_TOP_N,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> str:
    """select + package in one call — what circle_king.py invokes
    for 'temple ask'. Works for any box, not just 'code'."""
    selected = select_relevant_files(project, request_text, box=box, top_n=top_n, max_chars=max_chars)
    return package_content(project, selected, box=box)


# ── standalone CLI (like hermit.py: usable on its own or via circle_king.py) ─

def _flag_int(argv: list[str], flag: str, default: int) -> int:
    """Reads an integer value after `flag` in argv. If the flag is not there,
    returns `default`. If the flag is there but the value is missing or not an integer,
    prints a clear error and exits with code 1 — never an unhandled IndexError/
    ValueError with a stack trace all the way to the user."""
    if flag not in argv:
        return default
    idx = argv.index(flag)
    if idx + 1 >= len(argv):
        print(f"❌ {flag} richiede un valore numerico.")
        sys.exit(1)
    raw = argv[idx + 1]
    try:
        return int(raw)
    except ValueError:
        print(f"❌ {flag} vuole un intero, ricevuto: '{raw}'")
        sys.exit(1)


def _flag_str(argv: list[str], flag: str, default: str) -> str:
    """Like _flag_int but for string values (e.g. --box)."""
    if flag not in argv:
        return default
    idx = argv.index(flag)
    if idx + 1 >= len(argv):
        print(f"❌ {flag} richiede un valore.")
        sys.exit(1)
    return argv[idx + 1]


def _cli():
    if len(sys.argv) < 2:
        print("Uso:")
        print("  python temple.py sync <project> <cartella_sorgente> [--box nome] [--max-kb N]")
        print("  python temple.py list <project> [--box nome]")
        print("  python temple.py select <project> \"richiesta\" [--box nome] [--top-n N]")
        print(f"  (--box default: '{DEFAULT_BOX}')")
        sys.exit(1)

    action = sys.argv[1]

    if action == "sync":
        if len(sys.argv) < 4:
            print("Uso: python temple.py sync <project> <cartella_sorgente> [--box nome] [--max-kb N]")
            sys.exit(1)
        project, source = sys.argv[2], sys.argv[3]
        box    = _flag_str(sys.argv, "--box", DEFAULT_BOX)
        max_kb = _flag_int(sys.argv, "--max-kb", DEFAULT_MAX_FILE_KB)
        try:
            summary = sync_project(source, project, box=box, max_file_kb=max_kb)
        except FileNotFoundError as e:
            print(f"❌ {e}")
            sys.exit(1)
        print(f"✅ Sync completato: {summary}")

    elif action == "list":
        if len(sys.argv) < 3:
            print("Uso: python temple.py list <project> [--box nome]")
            sys.exit(1)
        box = _flag_str(sys.argv, "--box", DEFAULT_BOX)
        try:
            files = load_index(sys.argv[2], box=box)
        except FileNotFoundError as e:
            print(f"❌ {e}")
            sys.exit(1)
        for f in files:
            print(f"  {f['path']:<50} {f['size']:>8} byte")
        print(f"Totale: {len(files)} file (box '{box}')")

    elif action == "select":
        if len(sys.argv) < 4:
            print("Uso: python temple.py select <project> \"richiesta\" [--box nome] [--top-n N]")
            sys.exit(1)
        project, request_text = sys.argv[2], sys.argv[3]
        box   = _flag_str(sys.argv, "--box", DEFAULT_BOX)
        top_n = _flag_int(sys.argv, "--top-n", DEFAULT_TOP_N)
        try:
            selected = select_relevant_files(project, request_text, box=box, top_n=top_n)
        except FileNotFoundError as e:
            print(f"❌ {e}")
            sys.exit(1)
        for f in selected:
            print(f"  {f['path']:<50} {f['size']:>8} byte")
        print(f"Selezionati: {len(selected)} file (box '{box}')")

    else:
        print(f"Azione sconosciuta: {action}")
        sys.exit(1)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _cli()
