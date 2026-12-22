#!/usr/bin/env python3
"""
circle_reaper.py — The Reaper of Kingdom 2 (portable process supervisor).

Twin of K1's `reaper.py`. This header said `reaper.py` until 06/08 — copied
verbatim with the rest of the file, which is exactly how a twin drifts: the
copy is perfect except for the one line that says which copy you are reading.

DESIGN (v1): a SEPARATE process that LAUNCHES the Dragon as its child and watches it from
the OUTSIDE. This is the whole point — a guardian that lives inside the process it guards
dies with it. The Reaper survives the Dragon's compromise, sees the machine suffer even
when the Dragon is frozen, and can kill what runs amok. In the Kingdom's logic it is the
one figure with more power than the King: security does not wait for permission.

WHAT IT DOES
  - Supervisor: spawns the Dragon (own process group on POSIX) and owns its lifecycle.
  - Heartbeat watchdog: the Dragon writes a liveness file every few seconds. Because the
    Dragon's writer is an async coroutine, a stalled event loop (GIL lock, sync block)
    stops the file updating -> the Reaper sees a frozen Dragon even at low CPU.
  - Resource guard (needs psutil): system RAM warning/critical; Dragon CPU runaway over
    N consecutive polls; Dragon memory (USS) logged for later tuning.
  - Alarm channel (one-way): the Witch inside the Dragon drops an alarm file; the
    Reaper reads it and acts. The Dragon never reads the Reaper's space.
  - Gradual kill: SIGTERM -> wait grace period (long enough for the Dragon to checkpoint
    its SQLite DBs cleanly) -> SIGKILL. On POSIX, signals the whole process group.

PORTABILITY: stdlib + psutil only. No Redis, no FastAPI, no sockets — file-based IPC so it
runs identically on Linux/macOS/Windows, even a small PC. psutil is optional: without it,
heartbeat + lifecycle still work; only the resource guard is skipped (logged once).

This is v1: the solid, portable core. Hardening for the premium/sellable version (cgroups
v2 enforcement, privilege separation, pidfd/Job-Objects, anti-tamper) layers on top later.
"""
from __future__ import annotations

import re

import os
from circle_paths import circle_path
import sys
import json
import time
import signal
import logging
import subprocess
import hmac
import hashlib

_RE_COMMENTO_ENV = re.compile(r"\s#")  # 03/08 definitive audit: the cut
# NARROWED for the tables here too — a `#` inside the value survives,
# only `spazio + #` is a comment. The primary delivers `/data/box#1`
# whole: amputating it at read time was the same divergence, one floor below.


try:
    import psutil  # resource guard; optional — degrade gracefully if absent
except ImportError:
    psutil = None

# REAPER_LOG_LEVEL=WARNING silences the CPU/RAM INFO spam while keeping
# all WARNING/CRITICAL alerts (kills, SIGKILL, psutil warnings).
# The root logger level must also be set — otherwise basicConfig at INFO
# acts as a gatekeeper and filters child loggers before they can apply their own level.
_log_level = os.getenv("REAPER_LOG_LEVEL", "INFO").upper()
_numeric_level = getattr(logging, _log_level, logging.INFO)
logging.basicConfig(level=_numeric_level,
                    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
logger = logging.getLogger("Kingdom2.Reaper")
logger.setLevel(_numeric_level)


def _clean(name, default):
    raw = os.getenv(name)
    if raw is None:
        return default
    raw = _RE_COMMENTO_ENV.split(raw, maxsplit=1)[0].strip()
    return raw if raw != "" else default

def _f(name, default):
    try: return float(_clean(name, default))
    except ValueError: return float(default)

def _i(name, default):
    try: return int(_clean(name, default))
    except ValueError: return int(default)


def _sign_payload(payload: dict, secret: str) -> str:
    """HMAC-SHA256 over canonical JSON (keys sorted, no spaces), excluding
    "signature". IDENTICAL ALGORITHM to Docks.sign/_canonical in docks.py — an
    external verifier (Angel) gets the same result. Duplicated here instead
    of imported: reaper.py declares "stdlib + psutil only" (see the module
    docstring) and docks.py imports gatekeeper.py, which would break
    that property for a 4-line helper."""
    clean = {k: v for k, v in payload.items() if k != "signature"}
    canonical = json.dumps(clean, sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(secret.encode(), canonical, hashlib.sha256).hexdigest()


class ReaperConfig:
    """All thresholds tunable via env, so they can be tuned without touching code."""
    def __init__(self):
        # what to run as the child (the Dragon)
        self.target_cmd = _clean("REAPER_TARGET_CMD", f"{sys.executable} circle_dragon.py").split()
        # heartbeat: prefer /dev/shm (guaranteed RAM on Linux) to spare SSD wear
        # 03/08 — it was `_clean("KINGDOM_HEARTBEAT_FILE", default_hb)`: a
        # second environment read on top of a fallback already read from the table.
        # `circle_path()` does both things, and with the same cleaning (inline comment,
        # quotes, spaces). Found by the guard the day it learned to
        # see shortcuts like `_clean`/`_e` too.
        self.heartbeat_file = circle_path("KINGDOM_HEARTBEAT_FILE")
        self.heartbeat_dead_sec = _f("REAPER_HEARTBEAT_DEAD_SEC", "30")   # silence -> frozen
        self.boot_grace_sec = _f("REAPER_BOOT_GRACE_SEC", "60")           # ignore heartbeat while booting
        # alarm channel (Witch -> Reaper, one-way)
        self.alarm_file = circle_path("KINGDOM_ALARM_FILE")
        # resource guard (system RAM %)
        self.ram_warn_pct = _f("REAPER_RAM_WARN_PCT", "80")
        self.ram_crit_pct = _f("REAPER_RAM_CRIT_PCT", "92")
        # CPU runaway of the Dragon (and children)
        self.cpu_runaway_pct = _f("REAPER_CPU_RUNAWAY_PCT", "90")
        self.cpu_runaway_sec = _f("REAPER_CPU_RUNAWAY_SEC", "45")
        # hard memory leash: deny the child more than this many MB via the kernel (Linux/Mac).
        # 0 = off. The kernel enforces it even if the Reaper is busy — active, not passive.
        self.child_mem_limit_mb = _i("REAPER_CHILD_MEM_LIMIT_MB", "0")
        # polling + teardown
        self.poll_sec = _f("REAPER_POLL_SEC", "3")
        self.grace_sec = _f("REAPER_GRACE_SEC", "35")  # >= Dragon's internal 30s drain
        # restart policy with exponential backoff
        self.restart_on_death = _clean("REAPER_RESTART", "True") == "True"
        self.max_restarts = _i("REAPER_MAX_RESTARTS", "5")
        self.backoff_base_sec = _f("REAPER_BACKOFF_BASE_SEC", "2")   # 2,4,8,16... capped
        self.backoff_max_sec = _f("REAPER_BACKOFF_MAX_SEC", "60")
        self.backoff_reset_sec = _f("REAPER_BACKOFF_RESET_SEC", "300")  # stable this long -> reset count

        # ── status export (Angel, v1: read-only external watcher — see ANGEL_CHANGELOG.md) ──
        # Purely additive: nothing above this point changes, and if nothing ever reads
        # the file below, nothing here changes Reaper's own behaviour either.
        self.kingdom_name = _clean("REAPER_KINGDOM_NAME", "k2")
        self.status_file = circle_path("REAPER_STATUS_FILE")
        # HMAC secret shared with Angel (and with the Witch, for the CB marker below).
        # Empty by default = status file written UNSIGNED. Angel decides what an
        # unsigned file is worth; Reaper's own behaviour never depends on this value.
        self.status_secret = _clean("KINGDOM_STATUS_SECRET", "")
        # Read-only peek at the Witch's circuit-breaker marker, so Angel can learn
        # about it from ONE file (this one) instead of knowing the Witch's own layout.
        self.witch_state_file = circle_path("WITCH_STATE_FILE")


class Reaper:
    def __init__(self, cfg: ReaperConfig):
        self.cfg = cfg
        self.child: subprocess.Popen | None = None
        self.ps = None                      # psutil.Process wrapper of the child
        self._cpu_over_since: float | None = None
        self._restarts = 0
        self._spawn_time = 0.0              # for boot grace + backoff reset
        self._stop = False
        self._last_death_reason: str | None = None   # for the status file only

    # ----------------------------- lifecycle -----------------------------
    def spawn(self) -> None:
        """Launch the Dragon as a child in its own process group, optionally under a
        kernel-enforced memory limit (the hardware leash)."""
        env = dict(os.environ)
        env["KINGDOM_HEARTBEAT_FILE"] = self.cfg.heartbeat_file
        # Clear any stale alarm left by a previous crash: otherwise the Reaper would read
        # an old Witch alarm on the next poll and kill the freshly-spawned Dragon instantly.
        if os.path.exists(self.cfg.alarm_file):
            try:
                os.remove(self.cfg.alarm_file)
                logger.info("[REAPER] Allarme obsoleto rimosso prima dell'avvio (evita kill al boot).")
            except Exception:
                pass
        self._touch_heartbeat_baseline()
        kwargs = {}
        preexec = None
        if os.name == "posix":
            kwargs["start_new_session"] = True       # own process group -> killpg
            # hard memory leash: the kernel denies the child more than the limit (RLIMIT_AS),
            # enforced even when the Reaper is busy. Active prevention, not passive watching.
            if self.cfg.child_mem_limit_mb > 0:
                # Bind to a plain local int: preexec_fn runs in the post-fork/pre-exec limbo,
                # where touching self/self.cfg could hang on inherited locks. The child only
                # reads a simple number, nothing referencing the parent's object graph.
                limit_bytes = int(self.cfg.child_mem_limit_mb) * 1024 * 1024
                def _set_limit(_n=limit_bytes):
                    try:
                        import resource
                        resource.setrlimit(resource.RLIMIT_AS, (_n, _n))
                    except Exception:
                        pass
                preexec = _set_limit
        else:
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        logger.info(f"[REAPER] Evoco il Drago del Cerchio: {' '.join(self.cfg.target_cmd)}")
        self.child = subprocess.Popen(self.cfg.target_cmd, env=env, preexec_fn=preexec, **kwargs)
        self._spawn_time = time.time()
        self.ps = psutil.Process(self.child.pid) if psutil else None
        if self.ps:
            self.ps.cpu_percent(interval=None)       # prime the CPU delta counter

    def _touch_heartbeat_baseline(self) -> None:
        # write a fresh file so its mtime starts the clock now (no stale leftover)
        try:
            with open(self.cfg.heartbeat_file, "w") as f:
                f.write("baseline")
        except Exception:
            pass

    # ----------------------------- monitoring ----------------------------
    def _heartbeat_age(self) -> float | None:
        """Seconds since the heartbeat file was last written, by FILE MTIME — not by parsing
        a timestamp inside it. This avoids cross-process clock skew (NTP jumps) that could
        make the Reaper wrongly think the Dragon is dead. The OS mtime is the single clock."""
        try:
            return time.time() - os.path.getmtime(self.cfg.heartbeat_file)
        except Exception:
            return None

    def _check_resources(self) -> str | None:
        """Return a kill-reason if a hard limit is crossed, else None. Logs soft warnings."""
        if psutil is None:
            return None
        # system RAM
        vm = psutil.virtual_memory()
        if vm.percent >= self.cfg.ram_crit_pct:
            return f"RAM di sistema CRITICA: {vm.percent:.0f}% >= {self.cfg.ram_crit_pct:.0f}%"
        if vm.percent >= self.cfg.ram_warn_pct:
            logger.warning(f"[REAPER] RAM di sistema alta: {vm.percent:.0f}% (warning)")
        # Dragon process: CPU runaway + USS logging
        if self.ps is not None:
            try:
                with self.ps.oneshot():
                    cpu = self.ps.cpu_percent(interval=None)
                    try:
                        uss = self.ps.memory_full_info().uss / (1024 * 1024)
                    except Exception:
                        uss = self.ps.memory_info().rss / (1024 * 1024)  # fallback
                if cpu >= self.cfg.cpu_runaway_pct:
                    if self._cpu_over_since is None:
                        self._cpu_over_since = time.time()
                    elif time.time() - self._cpu_over_since >= self.cfg.cpu_runaway_sec:
                        return (f"CPU del Drago fuori controllo: {cpu:.0f}% per "
                                f">{self.cfg.cpu_runaway_sec:.0f}s")
                else:
                    self._cpu_over_since = None
                # Periodic status (every poll, e.g. every 3s) — this is telemetry noise,
                # not an event. DEBUG-only by design: never floods the log at INFO/WARNING,
                # regardless of REAPER_LOG_LEVEL. Enable REAPER_LOG_LEVEL=DEBUG to see it.
                logger.debug(f"[REAPER] Drago: CPU={cpu:.0f}% USS={uss:.0f}MB | "
                             f"RAM sistema={vm.percent:.0f}%")
            except psutil.NoSuchProcess:
                pass
        return None

    def _check_alarm(self) -> str | None:
        """One-way channel: the Witch drops an alarm file; we read & consume it."""
        try:
            if not os.path.exists(self.cfg.alarm_file):
                return None
            with open(self.cfg.alarm_file) as f:
                alarm = json.load(f)
            os.remove(self.cfg.alarm_file)                  # consume it
            action = str(alarm.get("action", "")).lower()
            reason = str(alarm.get("reason", "allarme dalla Strega"))
            src = str(alarm.get("source", "Strega"))
            if action in ("kill", "shutdown", "terminate"):
                return f"ALLARME {src.upper()} -> {action}: {reason}"
            logger.warning(f"[REAPER] Allarme non-letale dalla {src}: {reason}")
        except Exception as e:
            logger.warning(f"[REAPER] alarm file illeggibile: {e}")
        return None

    def _read_witch_cb(self) -> tuple[bool | None, float | None]:
        """Read-only access to the Witch's circuit breaker marker — never writes,
        never consumes/removes (unlike _check_alarm). (None, None) if the
        file does not exist or is unreadable: it is NOT an error, the Witch might not
        have written anything yet (e.g. Kingdom just started)."""
        try:
            with open(self.cfg.witch_state_file) as f:
                data = json.load(f)
            return bool(data.get("cb_tripped", False)), data.get("cb_trip_ts")
        except Exception:
            return None, None

    def _write_status(self, *, gave_up: bool, give_up_reason: str | None) -> None:
        """Exposes the Reaper's state to a possible external observer
        (Angel, v1 — see ANGEL_CHANGELOG.md). PURELY ADDITIVE write:
        any exception in here is only logged, NEVER propagated —
        this method must not be able to affect the Dragon's lifecycle
        in any case, not even if the destination path is (mis)configured.
        Rewritten at every tick of the poll loop: its mtime is thus also the
        Reaper's own heartbeat, independent of the Dragon's heartbeat
        (which survives the Reaper if the Reaper dies — the Dragon is left orphaned
        but would keep writing its own heartbeat on its own)."""
        try:
            cb_tripped, cb_trip_ts = self._read_witch_cb()
            payload = {
                "kingdom": self.cfg.kingdom_name,
                "ts": time.time(),
                "restarts": self._restarts,
                "max_restarts": self.cfg.max_restarts,
                "gave_up": gave_up,
                "give_up_reason": give_up_reason,
                "last_death_reason": self._last_death_reason,
                "witch_cb_tripped": cb_tripped,
                "witch_cb_trip_ts": cb_trip_ts,
            }
            if self.cfg.status_secret:
                payload["signature"] = _sign_payload(payload, self.cfg.status_secret)
            tmp = self.cfg.status_file + ".tmp"
            with open(tmp, "w") as f:
                json.dump(payload, f)
            os.replace(tmp, self.cfg.status_file)
        except Exception as e:
            logger.warning(f"[REAPER] Scrittura status file fallita (non fatale, Angel resterebbe cieco): {e}")

    # ----------------------------- teardown ------------------------------
    def graceful_kill(self, reason: str) -> None:
        """SIGTERM -> wait grace (Dragon checkpoints its DBs) -> SIGKILL. Group-wide on POSIX;
        on Windows, walk the child tree via psutil so Captains don't leak as orphans."""
        if self.child is None or self.child.poll() is not None:
            self._reap()  # nothing to kill, but make sure no zombie handle lingers
            return
        logger.critical(f"[REAPER] ☠️  Termino il Drago. Motivo: {reason}")
        # collect the whole tree before we start killing (Windows orphan fix)
        kids = []
        if psutil is not None and self.ps is not None:
            try:
                kids = self.ps.children(recursive=True)
            except Exception:
                kids = []
        try:
            if os.name == "posix":
                os.killpg(os.getpgid(self.child.pid), signal.SIGTERM)
            else:
                self.child.terminate()
                for k in kids:                       # Windows: terminate workers too
                    try: k.terminate()
                    except Exception: pass
        except Exception as e:
            logger.warning(f"[REAPER] SIGTERM fallito: {e}")
        try:
            self.child.wait(timeout=self.cfg.grace_sec)
            logger.info("[REAPER] Il Drago del Cerchio si è spento con grazia (DB salvati).")
            self._reap()
            return
        except subprocess.TimeoutExpired:
            logger.warning(f"[REAPER] Grace di {self.cfg.grace_sec:.0f}s scaduto -> SIGKILL.")
        try:
            if os.name == "posix":
                os.killpg(os.getpgid(self.child.pid), signal.SIGKILL)
            else:
                self.child.kill()
                for k in kids:
                    try: k.kill()
                    except Exception: pass
        except Exception as e:
            logger.error(f"[REAPER] SIGKILL fallito: {e}")
        self._reap()

    def _reap(self) -> None:
        """Always reap the Popen handle so no zombie/dangling handle leaks over long uptime."""
        if self.child is None:
            return
        try:
            self.child.wait(timeout=5)
        except Exception:
            pass

    # ----------------------------- main loop -----------------------------
    def run(self) -> None:
        # the Reaper's own shutdown: forward a graceful stop to the Dragon, then exit
        def _on_signal(signum, _frame):
            logger.info(f"[REAPER] Ricevuto segnale {signum}: spengo il Drago e esco.")
            self._stop = True
            self.graceful_kill("Reaper richiesto di fermarsi")
            sys.exit(0)
        for s in (signal.SIGINT, signal.SIGTERM):
            try: signal.signal(s, _on_signal)
            except Exception: pass

        if psutil is None:
            logger.warning("[REAPER] psutil assente: resource guard DISATTIVO "
                           "(heartbeat + ciclo di vita restano attivi). `pip install psutil` per attivarlo.")
        logger.info("=" * 72)
        logger.info("⚰️  CIRCLE REAPER SVEGLIO — guardiano esterno di Kingdom 2.")
        logger.info(f"   heartbeat={self.cfg.heartbeat_file} (morto a {self.cfg.heartbeat_dead_sec:.0f}s) "
                    f"| grace={self.cfg.grace_sec:.0f}s")
        logger.info("=" * 72)
        self.spawn()
        self._write_status(gave_up=False, give_up_reason=None)   # it exists already before the first tick

        while not self._stop:
            time.sleep(self.cfg.poll_sec)
            # Rewritten at every tick regardless of what happens below: its
            # mtime is the Reaper's own heartbeat (see the docstring of _write_status).
            self._write_status(gave_up=False, give_up_reason=None)

            # 1) child died on its own?
            code = self.child.poll()
            if code is not None:
                self._reap()
                uptime = time.time() - self._spawn_time
                logger.warning(f"[REAPER] Il Drago del Cerchio è morto (exit={code}, vissuto {uptime:.0f}s).")
                self._last_death_reason = f"exit={code}, vissuto {uptime:.0f}s"
                # if it ran healthily for a while, reset the restart counter (transient blip)
                if uptime >= self.cfg.backoff_reset_sec:
                    self._restarts = 0
                if not (self.cfg.restart_on_death and self._restarts < self.cfg.max_restarts):
                    give_up_reason = ("restart_on_death disattivato in config" if not self.cfg.restart_on_death
                                       else f"raggiunto REAPER_MAX_RESTARTS={self.cfg.max_restarts}")
                    logger.critical("[REAPER] Nessuna rinascita (limite raggiunto o disattivata). Esco.")
                    self._write_status(gave_up=True, give_up_reason=give_up_reason)
                    break
                self._restarts += 1
                self._write_status(gave_up=False, give_up_reason=None)  # updates now, does not wait for the next tick
                # exponential backoff: let the OS breathe instead of hammering respawns
                delay = min(self.cfg.backoff_base_sec * (2 ** (self._restarts - 1)),
                            self.cfg.backoff_max_sec)
                logger.info(f"[REAPER] Rinascita {self._restarts}/{self.cfg.max_restarts} "
                            f"tra {delay:.0f}s (backoff)...")
                time.sleep(delay)
                if self._stop:
                    break
                self._cpu_over_since = None
                self.spawn()
                continue

            # 2) frozen? (heartbeat stale) — but NOT during boot (models/DB init can be slow)
            if time.time() - self._spawn_time >= self.cfg.boot_grace_sec:
                age = self._heartbeat_age()
                if age is not None and age > self.cfg.heartbeat_dead_sec:
                    self.graceful_kill(f"Drago CONGELATO: nessun battito da {age:.0f}s")
                    continue

            # 3) alarm from the Witch?
            r = self._check_alarm()
            if r:
                self.graceful_kill(r)
                continue

            # 4) resource limits crossed?
            r = self._check_resources()
            if r:
                self.graceful_kill(r)
                continue

        logger.info("⚰️  CIRCLE REAPER si ritira.")


if __name__ == "__main__":
    Reaper(ReaperConfig()).run()