"""IP configuration listener — lets a technician re-address this Pi over the network.

The client's acceptance test drives this with Hercules (the SETUP/terminal utility):
it sends a line of text, the Pi validates it, applies the new address, restarts the
interface, and comes back up on the new IP. Hercules is a raw UDP/TCP terminal — it
speaks no protocol of its own — so the wire format below is ours, and the technician
types it.

    PING   <secret>
    STATUS <secret>
    SETIP  <secret> <ip> <netmask|prefix> <gateway> [confirm-window-seconds]
    CONFIRM <secret>
    REVERT  <secret>

Why UDP and not TCP: TCP means you must already know the Pi's address to open a
connection, which is precisely what you don't have when the address is wrong. UDP can
be BROADCAST to 255.255.255.255, so the Pi hears the technician even when it is
sitting on a misconfigured or unknown address. That is the difference between a rescue
tool and a tool that only works when you don't need it.

    ---------------------------------------------------------------------------
    Commit immediately (no confirm-or-revert)
    ---------------------------------------------------------------------------
    SETIP applies the new address AND makes it the permanent boot default in one
    step, then FreeSWITCH is restarted to rebind SIP. There is no confirmation
    window: pressing "Change address" in the dashboard is the confirmation, and the
    dashboard redirects to the new IP's login page. Validation up front (usable host
    address, gateway inside the subnet, no duplicate on the wire via arping) guards
    the common stranding mistakes; the address helper still stages before it commits,
    so a helper failure at the commit step reverts to the old address automatically.

    The CONFIRM and REVERT commands remain for manual/Hercules use, but the normal
    dashboard flow no longer needs a second confirmation.

Runs on the host (not in Docker) as the same unprivileged user that holds the sudoers
grant for the helper. See DEPLOYMENT.md.
"""
import hmac
import ipaddress
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time

# The secret lives in the same runtime settings store as the rest of the admin config
# (DB-backed, env fallback). Importable when run from pas-backend/ as PM2 does; if it
# isn't (standalone run, DB absent), fall back to the environment so the daemon still
# starts rather than failing closed on boot.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
try:
    from app import settings_store
except Exception:  # pragma: no cover - defensive
    settings_store = None

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("IPConfig")

# Loopback only: the IP change is driven from the dashboard (via the API on this box), so
# nothing off-box needs to reach the daemon. Binding 127.0.0.1 means it cannot be reached
# from the station switch at all, and — conveniently — loopback never goes down when eth0
# is re-addressed, so the socket survives the change. (The old 0.0.0.0 + shared-secret
# design existed for the external Hercules tool, which the product no longer uses.)
LISTEN_HOST = os.getenv("PAS_IP_LISTEN_HOST", "127.0.0.1")
LISTEN_PORT = int(os.getenv("PAS_IP_LISTEN_PORT", "8082"))  # 8081 is the LED daemon
HELPER = os.getenv("PAS_IP_HELPER", "/usr/local/sbin/pas-set-ip.sh")
STATE_DIR = os.getenv("PAS_IP_STATE_DIR", "/var/lib/pas")
PENDING_FILE = os.path.join(STATE_DIR, "ip-pending.json")

# Which interface to reconfigure. Empty = let the helper pick (the one holding the default
# route). SET THIS on a multi-homed Pi: if the box is also on Wi-Fi, wlan0 owns the default
# route and would be chosen over the wired interface you meant.
#
# It is passed to the helper as an ARGUMENT, never inherited: sudo's env_reset would drop
# it, and a setting that looks configured but does nothing is worse than no setting at all.
NET_IFACE = os.getenv("PAS_NET_IFACE", "")

# The FreeSWITCH container to restart after an address change. FreeSWITCH runs host-
# networked and freezes its bind IP at process start, so the ONLY reliable way to make
# SIP follow a new address is to restart the process. The `ads` user is in the `docker`
# group, so this needs no sudo.
FS_CONTAINER = os.getenv("PAS_FS_CONTAINER", "pas-freeswitch")

DEFAULT_WINDOW = 120
MIN_WINDOW = 30
MAX_WINDOW = 900  # 15 min — enough for the operator to re-address their own laptop
                  # when the Pi is being moved to a different subnet

# Wait this long after applying, then check we can still reach the new gateway. Catches
# gross errors without needing the operator to do anything. It does NOT replace CONFIRM:
# reaching the gateway says the Pi can talk to its router, not that anyone can talk to
# the Pi.
SELFCHECK_DELAY = 8

MAX_FAILED_AUTH = 5      # per source address...
AUTH_LOCKOUT = 60        # ...then ignore it for this long


class IPConfigDaemon:
    def __init__(self):
        self.lock = threading.RLock()
        self.pending: dict | None = None
        self.timer: threading.Timer | None = None
        self.sock: socket.socket | None = None
        self._secret_cache: tuple[float, str] = (0.0, "")
        self._failed: dict[str, list] = {}  # ip -> [count, first_failure_ts]
        self._sip_lock = threading.Lock()   # serialize SIP restarts (never overlap)

    # ---- secret ------------------------------------------------------------ #

    def secret(self) -> str:
        """Shared secret, cached briefly so a packet flood can't storm the DB."""
        now = time.monotonic()
        ts, val = self._secret_cache
        if now - ts < 10:
            return val
        value = ""
        if settings_store is not None:
            try:
                value = settings_store.get("ip_config_secret", "") or ""
            except Exception as e:
                logger.warning("settings lookup failed, falling back to env: %s", e)
        if not value:
            value = os.getenv("PAS_IP_SECRET", "")
        self._secret_cache = (now, value)
        return value

    def check_auth(self, supplied: str, addr: str) -> tuple[bool, str]:
        # Loopback is trusted: only a local process (the PAS API, driven by the
        # authenticated dashboard) can reach 127.0.0.1, and the daemon binds loopback only.
        # No shared secret — same trust model as the LED daemon on 8081.
        if addr in ("127.0.0.1", "::1"):
            return True, ""

        entry = self._failed.get(addr)
        if entry and entry[0] >= MAX_FAILED_AUTH and time.monotonic() - entry[1] < AUTH_LOCKOUT:
            return False, "ERROR too many failed attempts; try again later"

        expected = self.secret()
        if not expected:
            # Fail closed. An unauthenticated socket that reconfigures the network is
            # a way for anyone on the station switch to knock the PA system offline.
            return False, ("ERROR no shared secret is configured; set one in the "
                           "dashboard (Settings -> Network) before using this")

        if not hmac.compare_digest(supplied, expected):
            e = self._failed.setdefault(addr, [0, time.monotonic()])
            if time.monotonic() - e[1] >= AUTH_LOCKOUT:
                e[0], e[1] = 0, time.monotonic()
            e[0] += 1
            logger.warning("bad secret from %s (%d)", addr, e[0])
            return False, "ERROR bad secret"

        self._failed.pop(addr, None)
        return True, ""

    # ---- helper ------------------------------------------------------------ #

    def helper(self, *args: str) -> tuple[bool, str]:
        if not os.path.exists(HELPER):
            return False, f"helper not installed at {HELPER} (see deploy/pas-set-ip.sh)"
        prefix = ["--iface", NET_IFACE] if NET_IFACE else []
        try:
            # -n: fail fast if the sudoers grant is missing rather than hang on a prompt.
            r = subprocess.run(["sudo", "-n", HELPER, *prefix, *args],
                               capture_output=True, text=True, timeout=45)
        except Exception as e:
            return False, str(e)
        out = (r.stdout or "").strip()
        err = (r.stderr or "").strip()
        if r.returncode == 0:
            return True, out
        msg = (err or out or f"helper exited {r.returncode}").strip()
        # The helper prefixes its own failures with "ERROR:" (it is also run by hand).
        # Callers add their own prefix, so strip it rather than say "ERROR ERROR:".
        if msg.upper().startswith("ERROR:"):
            msg = msg[len("ERROR:"):].strip()
        return False, msg[:300]

    # ---- SIP stack ---------------------------------------------------------- #

    def _esl(self, command: str, timeout: float = 20.0) -> str:
        """Run one FreeSWITCH `api` command over ESL; return the reply, or '' on failure."""
        host = os.getenv("FREESWITCH_HOST") or os.getenv("FS_ESL_HOST", "127.0.0.1")
        port = int(os.getenv("FREESWITCH_ESL_PORT") or os.getenv("FS_ESL_PORT", "8021"))
        password = os.getenv("FS_ESL_PASSWORD", "ClueCon")
        try:
            with socket.create_connection((host, port), timeout=timeout) as s:
                s.settimeout(timeout)
                s.recv(4096)                                   # auth/request banner
                s.sendall(f"auth {password}\n\n".encode())
                s.recv(4096)
                s.sendall(f"api {command}\n\n".encode())
                return s.recv(8192).decode(errors="ignore")
        except Exception as e:
            logger.debug("ESL %r failed: %s", command, e)
            return ""

    def _sip_running(self) -> bool:
        return "RUNNING" in self._esl("sofia status")

    def restart_sip_async(self, reason: str) -> None:
        """Kick off restart_sip() in the background.

        It must never block the recv loop or the operator's reply: a container restart
        takes ~30-45s, and during that time the operator may be sending CONFIRM, which the
        daemon has to be free to answer. Everything the operator needs was already in the
        ACCEPTED reply, so the SIP outcome only needs to reach the log.
        """
        def run():
            ok, msg = self.restart_sip()
            logger.warning("SIP after %s: %s", reason, "back up" if ok else msg)
        threading.Thread(target=run, name="restart-sip", daemon=True).start()

    def restart_sip(self) -> tuple[bool, str]:
        """Make FreeSWITCH's SIP stack follow the interface to its new address.

        FreeSWITCH runs on the HOST network and freezes its bind IP (`local_ip_v4`) at
        PROCESS START. Move the address out from under it and the sofia profile does not
        rebind — it DIES. `sofia status` then reports "0 profiles 0 aliases": no listener,
        no registrations, no calls, no public address system.

        The nasty part is how healthy the unit looks meanwhile — API up, dashboard up,
        network exactly right, only telephony dead, and nothing saying so. It applies to
        the REVERT path too: putting the old address back does NOT put SIP back, and that
        path runs unattended on a timer. So this is called after EVERY address transition.

        The only reliable fix is restarting the FreeSWITCH PROCESS, which re-resolves
        local_ip_v4 at boot. An ESL `sofia profile ... restart` cannot — it rebinds to the
        OLD address. Worse, `sofia status` can read "RUNNING" for a moment right after the
        ESL restart before the profile collapses to "0 profiles", so trusting that check as
        a fast path gives a FALSE success and leaves SIP silently dead. This was seen in the
        field on a real IP change: the daemon logged "SIP rebound over ESL", skipped the
        container restart, and telephony stayed down. So: always restart the container on an
        address transition — never trust the ESL profile restart for a local_ip_v4 change.
        """
        # Never let two of these overlap (a revert can fire while an apply's restart is
        # still running). Second one just bows out — the first covers it.
        if not self._sip_lock.acquire(blocking=False):
            logger.info("SIP restart already in progress; skipping duplicate")
            return True, "SIP restart already in progress"
        try:
            time.sleep(3)  # let the new address settle before FreeSWITCH re-resolves it

            # Restart the FreeSWITCH PROCESS — the only thing that re-resolves the frozen
            # local_ip_v4. An ESL `sofia profile ... restart` rebinds to the OLD address and
            # can read RUNNING for a moment before collapsing to "0 profiles"; trusting that
            # transient RUNNING as a fast path gave a FALSE success on a real IP change and
            # left SIP dead. So skip ESL entirely and always restart the container.
            logger.warning("address changed — restarting the %s container to re-resolve "
                           "local_ip_v4", FS_CONTAINER)
            try:
                r = subprocess.run(["docker", "restart", FS_CONTAINER],
                                   capture_output=True, text=True, timeout=90)
            except Exception as e:
                logger.error("could not restart %s: %s — SIP IS DOWN", FS_CONTAINER, e)
                return False, (f"SIP is down; restart it by hand: docker restart {FS_CONTAINER} ({e})")
            if r.returncode != 0:
                err = (r.stderr or r.stdout).strip()[:160]
                logger.error("docker restart %s failed: %s — SIP IS DOWN", FS_CONTAINER, err)
                return False, (f"SIP is down and the container restart failed ({err}). "
                               f"Run: docker restart {FS_CONTAINER}")

            # FreeSWITCH takes a while to boot and reopen ESL. Wait for sofia to be RUNNING.
            deadline = time.time() + 60
            while time.time() < deadline:
                time.sleep(3)
                if self._sip_running():
                    logger.warning("SIP back up after restarting %s", FS_CONTAINER)
                    return True, f"{FS_CONTAINER} restarted; SIP is back up"

            logger.error("SIP did NOT recover after restarting %s — telephony is down", FS_CONTAINER)
            return False, (f"SIP did not recover after restarting {FS_CONTAINER}; "
                           "the unit needs manual attention")
        finally:
            self._sip_lock.release()

    def sip_registrations(self) -> list[str]:
        """Which SIP endpoints are registered right now (softphones, zone amplifiers).

        Every one of these is about to lose contact: they register to the address we are
        about to move away from. The amplifiers in particular hard-code the Pi's IP in
        their pjsua config AND do not retry a failed registration — so an address change
        takes each zone silent until someone edits config.cfg and restarts pjsua on the
        board. Say so before doing it, not after.
        """
        host = os.getenv("FREESWITCH_HOST") or os.getenv("FS_ESL_HOST", "127.0.0.1")
        port = int(os.getenv("FREESWITCH_ESL_PORT") or os.getenv("FS_ESL_PORT", "8021"))
        password = os.getenv("FS_ESL_PASSWORD", "ClueCon")
        try:
            with socket.create_connection((host, port), timeout=5) as s:
                s.settimeout(8)
                s.recv(4096)
                s.sendall(f"auth {password}\n\n".encode())
                s.recv(4096)
                s.sendall(b"api sofia status profile internal reg\n\n")
                out = s.recv(65536).decode(errors="ignore")
        except Exception:
            return []
        users = []
        for line in out.splitlines():
            if line.startswith("User:"):
                users.append(line.split(":", 1)[1].strip())
        return users

    def status(self) -> dict:
        ok, out = self.helper("status")
        data = {}
        if ok:
            try:
                data = json.loads(out.splitlines()[-1])
            except Exception:
                data = {"raw": out}
        else:
            data = {"error": out}
        with self.lock:
            if self.pending:
                data["pending"] = {
                    "address": self.pending["address"],
                    "gateway": self.pending["gateway"],
                    "seconds_remaining": max(0, int(self.pending["deadline"] - time.time())),
                }
            else:
                data["pending"] = None
        return data

    # ---- pending state (survives a crash of this process) ------------------- #

    def write_pending(self, state: dict) -> None:
        try:
            os.makedirs(STATE_DIR, exist_ok=True)
            tmp = PENDING_FILE + ".tmp"
            with open(tmp, "w") as f:
                json.dump(state, f)
            os.replace(tmp, PENDING_FILE)
        except Exception as e:
            logger.error("could not persist pending state: %s", e)

    def clear_pending(self) -> None:
        with self.lock:
            self.pending = None
            if self.timer:
                self.timer.cancel()
                self.timer = None
        try:
            os.remove(PENDING_FILE)
        except FileNotFoundError:
            pass
        except Exception as e:
            logger.error("could not clear pending state: %s", e)

    def recover(self) -> None:
        """On startup, an unconfirmed change is by definition unconfirmed. Revert it."""
        try:
            with open(PENDING_FILE) as f:
                state = json.load(f)
        except FileNotFoundError:
            return
        except Exception as e:
            logger.error("unreadable pending state, reverting to be safe: %s", e)
            self.do_revert("unreadable pending state")
            return

        remaining = state.get("deadline", 0) - time.time()
        if remaining <= 0:
            logger.warning("found an expired unconfirmed change on startup — reverting")
            self.do_revert("expired while this daemon was not running")
            return

        # Still inside the window: resume the timer so the operator keeps their chance.
        logger.warning("resuming an unconfirmed change with %ds left", int(remaining))
        with self.lock:
            self.pending = state
            self.timer = threading.Timer(remaining, self.on_timeout)
            self.timer.daemon = True
            self.timer.start()

    # ---- actions ----------------------------------------------------------- #

    def do_revert(self, why: str) -> tuple[bool, str]:
        ok, out = self.helper("revert")
        self.clear_pending()
        if ok:
            logger.warning("REVERTED (%s): %s", why, out)
            # The address moved again, so sofia is dead again. This path usually runs on a
            # timer with nobody watching — leaving SIP down here would mean the "safety
            # net" silently takes the station's PA offline while restoring the network.
            self.restart_sip_async("revert")
        else:
            logger.error("REVERT FAILED (%s): %s — the unit may need physical access", why, out)
        return ok, out

    def on_timeout(self) -> None:
        with self.lock:
            if not self.pending:
                return
        logger.warning("confirmation window expired — putting the old address back")
        self.do_revert("not confirmed in time")

    def self_check(self, gateway: str) -> None:
        """Cheap sanity check after applying: can we still see our own gateway?"""
        time.sleep(SELFCHECK_DELAY)
        with self.lock:
            if not self.pending or self.pending["gateway"] != gateway:
                return  # already confirmed or reverted
        try:
            r = subprocess.run(["ping", "-c", "2", "-W", "2", gateway],
                               capture_output=True, timeout=15)
            reachable = r.returncode == 0
        except Exception:
            reachable = False
        if not reachable:
            logger.error("gateway %s unreachable after the change — reverting early", gateway)
            self.do_revert(f"gateway {gateway} unreachable")

    # ---- commands ---------------------------------------------------------- #

    def send(self, addr: tuple[str, int], text: str) -> None:
        """Fire a datagram at the caller now, without waiting for the command to finish."""
        try:
            if self.sock:
                self.sock.sendto(text.encode("utf-8"), addr)
        except Exception as e:
            logger.warning("could not send to %s: %s", addr, e)

    def cmd_setip(self, parts: list[str], peer: tuple[str, int]) -> str:
        if len(parts) < 3:
            return "ERROR usage: SETIP <secret> <ip> <netmask|prefix> <gateway> [window-seconds]"
        ip_s, mask_s, gw_s = parts[0], parts[1], parts[2]

        window = DEFAULT_WINDOW
        if settings_store is not None:
            try:
                window = int(settings_store.get("ip_confirm_window", str(DEFAULT_WINDOW)) or DEFAULT_WINDOW)
            except Exception:
                window = DEFAULT_WINDOW
        if len(parts) >= 4:
            try:
                window = int(parts[3])
            except ValueError:
                return "ERROR window must be a whole number of seconds"
        window = max(MIN_WINDOW, min(MAX_WINDOW, window))

        try:
            prefix = _prefix_from_mask(mask_s)
            new_ip = ipaddress.IPv4Address(ip_s)
            net = ipaddress.IPv4Network(f"{ip_s}/{prefix}", strict=False)
            gw = ipaddress.IPv4Address(gw_s)
        except ValueError as e:
            return f"ERROR {e}"

        if new_ip.is_loopback or new_ip.is_multicast or new_ip.is_reserved or new_ip.is_unspecified:
            return f"ERROR {new_ip} is not a usable host address"
        if prefix <= 30 and new_ip in (net.network_address, net.broadcast_address):
            return f"ERROR {new_ip} is the network/broadcast address of {net}"
        if gw == new_ip:
            return "ERROR the gateway cannot be the same as the device address"
        # The single most common way to strand a box: a gateway it can never reach.
        if gw not in net:
            return f"ERROR gateway {gw} is not inside {net} — the Pi could not reach it"

        with self.lock:
            if self.pending:
                return ("ERROR a change is already pending — CONFIRM or REVERT it first "
                        f"({int(self.pending['deadline'] - time.time())}s left)")
            # Claim the slot before the helper runs, so a second SETIP racing in on
            # another packet can't stage on top of this one.
            self.pending = {
                "address": f"{new_ip}/{prefix}",
                "gateway": str(gw),
                "deadline": time.time() + window,
            }

        # ------------------------------------------------------------------ #
        # Acknowledge BEFORE touching the interface. This reply is the only one we can
        # be sure reaches the operator.
        #
        # Once the address changes, our replies go out with the NEW source address —
        # different from the one the operator sent to. A stateful firewall on their side
        # (macOS ships with one on; corporate laptops are worse) sees that as unsolicited
        # inbound traffic and silently drops it. They would fire the most dangerous command
        # in the system and see nothing at all: no confirmation that it worked, and no idea
        # they are on a countdown. That defeats confirm-or-revert entirely.
        #
        # So everything the operator MUST know goes in this datagram, and the later one is
        # treated as a bonus that may never arrive.
        # ------------------------------------------------------------------ #
        regs = self.sip_registrations()
        warn = ""
        if regs:
            warn = (f" WARNING: {len(regs)} SIP endpoint(s) registered here will LOSE CONTACT "
                    f"({', '.join(regs[:4])}) — each zone amplifier hard-codes this IP and does "
                    f"not retry, so you must update its config and restart it afterwards.")

        self.send(peer, (
            f"ACCEPTED {new_ip}/{prefix} gw {gw} — applying now and making it permanent. "
            f"Reconnect on {new_ip}. If you see no further reply, that is normal: this is the "
            f"last message that can reach you from the old address." + warn
        ))

        ok, out = self.helper("stage", str(new_ip), str(prefix), str(gw))
        if not ok:
            self.clear_pending()
            return f"ERROR {out}"

        # Commit immediately — there is no confirm-or-revert window. Pressing
        # "Change address" in the dashboard IS the confirmation; the dashboard then
        # redirects to the new IP's login page. So make the staged profile the boot
        # default right here instead of arming a revert timer.
        ok, cout = self.helper("confirm")
        if not ok:
            # The address is live but could not be made boot-permanent. Rather than
            # leave the box on an unconfirmed profile with no timer to catch it, put
            # the old address back and report the failure.
            self.do_revert(f"could not make {new_ip} permanent: {cout}")
            return f"ERROR applied {new_ip} but could not make it permanent ({cout}); reverted to the old address"

        self.clear_pending()   # committed — nothing pending, no timer, no self-check revert

        # SIP does not survive the address moving out from under it. Kick the rebind
        # off in the background (it may restart FreeSWITCH, ~30-45s).
        self.restart_sip_async("apply")

        logger.warning("applied %s/%d gw %s and made it permanent", new_ip, prefix, gw)
        # Best-effort second datagram (from the NEW address, so a firewall may drop it).
        return (f"APPLIED {new_ip}/{prefix} gw {gw} — now permanent and will survive a reboot. "
                f"Reconnect on {new_ip}. FreeSWITCH is restarting to rebind SIP; once it is "
                f"back, RESTART EACH ZONE AMPLIFIER — they register to the old address and do "
                f"not retry.")

    def cmd_confirm(self) -> str:
        with self.lock:
            if not self.pending:
                return "ERROR nothing is pending"
            addr = self.pending["address"]
        ok, out = self.helper("confirm")
        if not ok:
            return f"ERROR {out}"
        self.clear_pending()
        logger.warning("CONFIRMED %s", addr)
        return f"CONFIRMED {addr} is now permanent and will survive a reboot."

    def cmd_revert(self) -> str:
        with self.lock:
            if not self.pending:
                return "ERROR nothing is pending"
        ok, out = self.do_revert("operator asked")
        return f"REVERTED {out}" if ok else f"ERROR {out}"

    def handle(self, raw: bytes, addr: tuple[str, int]) -> str | None:
        try:
            line = raw.decode("utf-8", errors="replace").strip()
        except Exception:
            return None
        if not line:
            return None

        parts = line.split()
        verb = parts[0].upper()
        if verb not in ("PING", "STATUS", "SETIP", "CONFIRM", "REVERT"):
            return "ERROR unknown command (PING|STATUS|SETIP|CONFIRM|REVERT)"
        if len(parts) < 2:
            return f"ERROR {verb} requires the shared secret"

        ok, msg = self.check_auth(parts[1], addr[0])
        if not ok:
            return msg

        rest = parts[2:]
        if verb == "PING":
            st = self.status()
            return f"PONG {socket.gethostname()} {st.get('address', '?')}"
        if verb == "STATUS":
            return "STATUS " + json.dumps(self.status())
        if verb == "SETIP":
            return self.cmd_setip(rest, addr)
        if verb == "CONFIRM":
            return self.cmd_confirm()
        if verb == "REVERT":
            return self.cmd_revert()
        return None

    # ---- main loop --------------------------------------------------------- #

    def run(self) -> None:
        self.recover()

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Deliberately NO SO_REUSEADDR: on BSD/macOS it would let a second copy of this
        # daemon bind the same port, and two copies means two revert timers racing over
        # one interface. Binding must fail loudly if one is already running — an easy
        # mistake to make, since we ship both a PM2 entry and a systemd unit.
        #
        # Bound to loopback (see LISTEN_HOST): only the local API reaches it, and loopback
        # stays up across the interface re-address.
        try:
            self.sock.bind((LISTEN_HOST, LISTEN_PORT))
        except OSError as e:
            logger.error("cannot bind %s:%d (%s) — is another pas-ipcfg already running?",
                         LISTEN_HOST, LISTEN_PORT, e)
            raise

        logger.info("IP config listener on %s:%d (helper: %s) — loopback only, dashboard-driven",
                    LISTEN_HOST, LISTEN_PORT, HELPER)

        while True:
            try:
                data, addr = self.sock.recvfrom(2048)
            except OSError as e:
                # The interface goes down and up underneath us during a change; that is
                # the whole point of binding 0.0.0.0. Don't die on a transient error.
                logger.warning("socket error, continuing: %s", e)
                time.sleep(0.5)
                continue

            try:
                reply = self.handle(data, addr)
            except Exception as e:
                logger.exception("error handling %r", data[:120])
                reply = f"ERROR internal: {e}"

            if reply:
                try:
                    self.sock.sendto(reply.encode("utf-8"), addr)
                except Exception as e:
                    # Expected for the packet that follows an address change.
                    logger.warning("could not reply to %s: %s", addr, e)


def _prefix_from_mask(token: str) -> int:
    """Accept either a prefix ('24') or a dotted netmask ('255.255.255.0')."""
    if token.isdigit():
        p = int(token)
        if not 1 <= p <= 32:
            raise ValueError(f"prefix {p} out of range (1-32)")
        return p
    # IPv4Network rejects non-contiguous masks like 255.0.255.0 for us.
    return ipaddress.IPv4Network(f"0.0.0.0/{token}").prefixlen


if __name__ == "__main__":
    IPConfigDaemon().run()
