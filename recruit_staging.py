"""
recruit_staging.py — where K2 ACCUMULATES the recruit data (model performance:
failures, latency, cost) of each kingdom, waiting for the recruit reunion.

One JSON file per kingdom, last-writer-wins: the reunion (rare, elsewhere)
reads the latest snapshot of every kingdom all together. Two principles, on purpose:

  1) TRANSPORT-AGNOSTIC — it does not care whether the data arrived by Royal
     Mail (Palace) or by Pyramid (K1): whoever receives them calls stage(), here
     it is written and that is all. A new kingdom tomorrow plugs in with no change.

  2) SEPARATE FROM THE REUNION — accumulating NEVER starts a circle. The
     staging is data at rest, ready to be read; the reunion is another moment.

Atomic write (tmp + os.replace, like Pyramid and RoyalMail): a reunion that
reads never catches a half-written file. No external dependency, only
stdlib — it must be able to run wherever K2 runs.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger("Circle.RecruitStaging")


def _safe_name(kingdom: str) -> str:
    """Kingdom name -> safe filename (no path separators, no surprises)."""
    base = "".join(c if (c.isalnum() or c in "-_") else "_" for c in (kingdom or "unknown"))
    return (base or "unknown").lower()


class RecruitStaging:
    def __init__(self, base_dir: str):
        self.base_dir = base_dir
        os.makedirs(base_dir, exist_ok=True)
        logger.info(f"[RECRUIT_STAGING] Pronto. Dir: {base_dir}")

    def _path(self, kingdom: str) -> str:
        return os.path.join(self.base_dir, f"{_safe_name(kingdom)}.json")

    def stage(self, kingdom: str, payload: Dict[str, Any]) -> str:
        """Latest recruit snapshot of `kingdom` -> file (last one wins). Returns the
        path written. Atomic write: if anything fails, the previous file
        stays intact, never a half-written one."""
        doc = {"kingdom": kingdom, "ts": time.time(), "payload": payload}
        path = self._path(kingdom)
        fd, tmp = tempfile.mkstemp(dir=self.base_dir, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(doc, f, ensure_ascii=False)
            os.replace(tmp, path)  # atomic on the same filesystem
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return path

    def read_all(self) -> List[Dict[str, Any]]:
        """All the latest snapshots, one per kingdom (sorted by file name, stable).
        A corrupt file is skipped with a warning, it does not block the others —
        the reunion must be able to read the rest even if one kingdom wrote
        garbage."""
        out: List[Dict[str, Any]] = []
        try:
            names = sorted(os.listdir(self.base_dir))
        except FileNotFoundError:
            return out
        for name in names:
            if not name.endswith(".json"):
                continue
            fp = os.path.join(self.base_dir, name)
            try:
                with open(fp, encoding="utf-8") as f:
                    out.append(json.load(f))
            except Exception as e:
                logger.warning(f"[RECRUIT_STAGING] file illeggibile saltato ({name}): {e}")
                continue
        return out

    def read_one(self, kingdom: str) -> Optional[Dict[str, Any]]:
        path = self._path(kingdom)
        if not os.path.exists(path):
            return None
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    def kingdoms(self) -> List[str]:
        """The kingdoms that have staged data, from the doc (not from the filename)."""
        return [d.get("kingdom", "unknown") for d in self.read_all()]
