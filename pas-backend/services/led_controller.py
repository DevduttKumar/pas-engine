import socket
import threading
import time
import json
import logging
import os

class _MockLED:
    """Stand-in used when there is no GPIO. Lights nothing."""
    def __init__(self, pin):
        self.pin = pin
        self.state = False
    def on(self):
        self.state = True
    def off(self):
        self.state = False


# Catch Exception, not just ImportError: gpiozero imports fine but raises BadPinFactory at
# LED() time when no backend (lgpio) is present — which is its own silent-failure mode.
MOCK_REASON = ""
try:
    from gpiozero import LED
    MOCK_MODE = False
except Exception as e:
    LED = _MockLED
    MOCK_MODE = True
    MOCK_REASON = f"{type(e).__name__}: {e}"

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("LEDController")


def _announce_mock():
    """Say it loudly. This failure shipped to a customer precisely because it was quiet.

    On the first client unit every LED was dead for five hours: gpiozero was missing from
    the venv, so this module silently swapped in a fake LED, PM2 reported the process
    `online` with zero restarts, and the daemon happily processed CALL:RINGING messages
    into a boolean nobody could see. Nothing anywhere said "no GPIO".
    """
    logger.error("=" * 72)
    logger.error("GPIO UNAVAILABLE — RUNNING IN MOCK MODE. NO LED WILL EVER LIGHT.")
    logger.error("  reason: %s", MOCK_REASON or "gpiozero not importable")
    logger.error("  fix:    sudo apt-get install -y python3-gpiozero python3-lgpio")
    logger.error("          and run this with the SYSTEM python3, not the venv")
    logger.error("          (led_controller needs no venv packages — only gpiozero)")
    logger.error("=" * 72)

PIN_HEARTBEAT = 17
PIN_READINESS = 27
PIN_CALL = 22
PIN_BROADCAST = 23

state = {
    "sys_stable": False,
    "sys_error": False,
    "call_state": "IDLE",
    "zone_index": 0,
    "broadcast_active": False
}

def save_state():
    try:
        with open("/tmp/pas_led_state.json", "w") as f:
            # `mock` matters: without it, this file shows call_state flipping to RINGING
            # while no LED is lit, which reads as "working".
            json.dump({**state, "mock": MOCK_MODE}, f)
    except Exception:
        pass

class LEDManager:
    def __init__(self):
        global MOCK_MODE, MOCK_REASON
        try:
            self.led_hb = LED(PIN_HEARTBEAT)
            self.led_ready = LED(PIN_READINESS)
            self.led_call = LED(PIN_CALL)
            self.led_bcast = LED(PIN_BROADCAST)
        except Exception as e:
            # gpiozero imported but has no usable backend (missing lgpio on a Pi 5), or the
            # user is not in the `gpio` group. Degrade to mock rather than crash-loop under
            # PM2 — but SAY SO.
            MOCK_MODE = True
            MOCK_REASON = f"{type(e).__name__}: {e}"
            self.led_hb = _MockLED(PIN_HEARTBEAT)
            self.led_ready = _MockLED(PIN_READINESS)
            self.led_call = _MockLED(PIN_CALL)
            self.led_bcast = _MockLED(PIN_BROADCAST)
        self.running = True

    def run(self):
        if MOCK_MODE:
            _announce_mock()
        else:
            logger.info("GPIO active — LEDs on BCM %d/%d/%d/%d",
                        PIN_HEARTBEAT, PIN_READINESS, PIN_CALL, PIN_BROADCAST)
        save_state()
        threading.Thread(target=self.udp_listener, daemon=True).start()
        threading.Thread(target=self.health_monitor, daemon=True).start()
        
        threading.Thread(target=self.animate_heartbeat, daemon=True).start()
        threading.Thread(target=self.animate_readiness, daemon=True).start()
        threading.Thread(target=self.animate_call, daemon=True).start()
        threading.Thread(target=self.animate_broadcast, daemon=True).start()

        logger.info("LED Controller started.")
        while self.running:
            time.sleep(1)

    def udp_listener(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(('127.0.0.1', 8081))
        while self.running:
            data, _ = sock.recvfrom(1024)
            msg = data.decode('utf-8').strip()
            parts = msg.split(':')
            
            if parts[0] == "CALL":
                state["call_state"] = parts[1]
                if parts[1] == "ZONE" and len(parts) > 2:
                    try: state["zone_index"] = int(parts[2])
                    except: pass
            elif parts[0] == "BCAST":
                state["broadcast_active"] = (parts[1] == "START")
            save_state()

    def health_monitor(self):
        time.sleep(10)
        state["sys_stable"] = True
        save_state()
        while self.running:
            has_error = False
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(1)
            if sock.connect_ex(('127.0.0.1', 8000)) != 0:
                has_error = True
            sock.close()
            if state["sys_error"] != has_error:
                state["sys_error"] = has_error
                save_state()
            time.sleep(5)

    def animate_heartbeat(self):
        while self.running:
            self.led_hb.on(); time.sleep(0.5 if state["sys_stable"] else 0.1)
            self.led_hb.off(); time.sleep(0.5 if state["sys_stable"] else 0.1)

    def animate_readiness(self):
        while self.running:
            if state["sys_error"]:
                self.led_ready.on(); time.sleep(0.5)
                self.led_ready.off(); time.sleep(0.5)
            else:
                self.led_ready.off(); time.sleep(1)

    def animate_call(self):
        while self.running:
            cs = state["call_state"]
            if cs == "IDLE":
                self.led_call.off(); time.sleep(0.1)
            elif cs == "RINGING":
                self.led_call.on(); time.sleep(0.25)
                self.led_call.off(); time.sleep(0.25)
            elif cs == "AUTH":
                self.led_call.on(); time.sleep(0.5)
                self.led_call.off(); time.sleep(0.5)
            elif cs == "ZONE":
                for _ in range(max(1, state["zone_index"])):
                    self.led_call.on(); time.sleep(0.3)
                    self.led_call.off(); time.sleep(0.3)
                time.sleep(1) 
            elif cs == "RECORDING":
                self.led_call.on(); time.sleep(0.5)

    def animate_broadcast(self):
        while self.running:
            if state["broadcast_active"]:
                self.led_bcast.on(); time.sleep(0.1)
                self.led_bcast.off(); time.sleep(0.1)
            else:
                self.led_bcast.off(); time.sleep(0.5)

if __name__ == "__main__":
    manager = LEDManager()
    manager.run()
