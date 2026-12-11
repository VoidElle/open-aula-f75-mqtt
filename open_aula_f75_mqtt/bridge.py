"""Bridge between the AULA F75 and Home Assistant: publishes it through MQTT discovery and applies commands."""

import argparse
import ctypes
import ctypes.util
import glob
import json
import logging
import os
import queue
import select
import struct
import sys
import threading
import time

import open_aula_f75_api as aula
import paho.mqtt.client as mqtt

log = logging.getLogger("open_aula_f75_mqtt")

RETRY_SECONDS = 10  # wait before reopening the keyboard after it was lost

_EVENT = struct.Struct("llHHi")  # struct input_event: time, type, code, value

def key_pressed(data: bytes) -> bool:
    """Whether raw /dev/input events hold a key press or repeat (EV_KEY, keyboard codes below the buttons)."""
    for i in range(0, len(data) - _EVENT.size + 1, _EVENT.size):
        _, _, kind, code, value = _EVENT.unpack_from(data, i)
        if kind == 1 and code < 0x100 and value in (1, 2):
            return True
    return False

class _KeyWatch(threading.Thread):
    """Reads every readable /dev/input/event* device and keeps the time of the last key press. Linux has no
    input-idle API shared by X11, Wayland and the console. Devices plugged in later are picked up."""

    def __init__(self):
        super().__init__(daemon=True, name="key-watch")
        self.fds: dict[str, int] = {}
        self.last = time.monotonic()
        self.scan()

    def scan(self):
        for path in glob.glob("/dev/input/event*"):
            if path not in self.fds:
                try:
                    self.fds[path] = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                except OSError:
                    pass  # not readable: the user is not in the input group

    def run(self):
        scanned = time.monotonic()
        while True:
            by_fd = {fd: path for path, fd in self.fds.items()}
            for fd in select.select(list(by_fd), [], [], 10)[0]:
                try:
                    data = os.read(fd, _EVENT.size * 64)
                except OSError:  # unplugged
                    data = b""
                if not data:  # gone: select would report it ready forever
                    os.close(fd)
                    del self.fds[by_fd[fd]]
                elif key_pressed(data):
                    self.last = time.monotonic()
            if time.monotonic() - scanned >= 10:  # new devices, at most every 10 s
                self.scan()
                scanned = time.monotonic()


if sys.platform == "darwin":
    _since_event = ctypes.CDLL(ctypes.util.find_library("CoreGraphics")).CGEventSourceSecondsSinceLastEventType
    _since_event.restype, _since_event.argtypes = ctypes.c_double, [ctypes.c_int32, ctypes.c_uint32]

    def seconds_since_typing() -> float | None:
        """Seconds since a key was last pressed, on any keyboard."""
        return _since_event(1, 10)  # kCGEventSourceStateHIDSystemState, kCGEventKeyDown

elif sys.platform == "win32":

    class _LastInputInfo(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint32)]

    def seconds_since_typing() -> float | None:
        """Seconds since the last input of the session, keyboard or mouse: Windows has no keyboard-only counter."""
        info = _LastInputInfo(ctypes.sizeof(_LastInputInfo))
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        return ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000  # tick count wraps

else:
    _watch: "_KeyWatch | None" = None

    def seconds_since_typing() -> float | None:
        """Seconds since a key was last pressed, or None when no input device is readable."""
        global _watch
        if _watch is None:
            _watch = _KeyWatch()
            if not _watch.fds:
                log.warning("no readable /dev/input device: commands are written at once (add the user to the "
                            "input group to wait for typing to stop)")
            _watch.start()
        return time.monotonic() - _watch.last if _watch.fds else None


def queue_command(pending: dict[str, str], key: str, payload: str) -> None:
    """Keeps the last command of each entity until the keyboard can be written. Two light commands that both turn it
    on merge, so a brightness sent after a color keeps the color."""
    if key == "light" and key in pending:
        try:
            old, new = json.loads(pending[key]), json.loads(payload)
        except ValueError:
            old = new = None
        if isinstance(old, dict) and isinstance(new, dict) and old.get("state") == new.get("state") == "ON":
            payload = json.dumps({**old, **new})
    pending.pop(key, None)
    pending[key] = payload  # applied in the order they last arrived


def sleep_label(seconds: int) -> str:
    if seconds == 0:
        return "never"
    return f"{seconds // 60} min" if seconds % 60 == 0 else f"{seconds} s"


EFFECT_BY_NAME = {name: code for code, name in aula.EFFECTS.items()}
SLEEP_BY_LABEL = {sleep_label(s): s for s in sorted(aula.SLEEP_TIMES, key=lambda s: s or 10**9)}  # "never" last
SWITCHES = {"mac_mode": "set_mac_mode", "win_lock": "set_win_lock", "low_latency": "set_low_latency"}


def on_off(value: bool | None) -> str | None:
    return None if value is None else ("ON" if value else "OFF")


def discovery(node_id: str, base: str) -> dict[str, str]:
    """Retained MQTT discovery configs, {topic: payload}. Every entity reads one JSON state topic."""
    device = {"identifiers": [node_id], "name": "AULA F75", "manufacturer": "AULA", "model": "F75"}
    entities = [
        ("sensor", "battery", "Battery", {"device_class": "battery", "unit_of_measurement": "%",
                                          "state_class": "measurement"}),
        ("sensor", "connection", "Connection", {"entity_category": "diagnostic"}),
        ("binary_sensor", "cable", "USB cable", {"device_class": "plug", "entity_category": "diagnostic"}),
        ("select", "light_effect", "Light effect", {"options": list(aula.EFFECTS.values())}),
        ("number", "brightness", "Effect brightness", {"min": min(aula.BRIGHTNESS_LEVELS),
                                                       "max": max(aula.BRIGHTNESS_LEVELS), "mode": "slider"}),
        ("number", "speed", "Effect speed", {"min": min(aula.LEVELS), "max": max(aula.LEVELS), "mode": "slider"}),
        ("select", "polling_rate", "Polling rate", {"options": [str(hz) for hz in sorted(aula.POLLING_RATES)],
                                                    "entity_category": "config"}),
        ("select", "sleep_timer", "Sleep timer", {"options": list(SLEEP_BY_LABEL), "entity_category": "config"}),
        ("switch", "mac_mode", "macOS mode", {"entity_category": "config"}),
        ("switch", "win_lock", "Win key lock", {"entity_category": "config"}),
        ("switch", "low_latency", "Low latency", {"entity_category": "config"}),
    ]
    configs = {}
    for component, key, name, extra in entities:
        config = {
            "name": name,
            "unique_id": f"{node_id}_{key}",
            "state_topic": f"{base}/state",
            "value_template": f"{{{{ value_json.{key} }}}}",
            "availability_topic": f"{base}/availability",
            "device": device,
            **extra,
        }
        if component not in ("sensor", "binary_sensor"):
            config["command_topic"] = f"{base}/{key}/set"
        configs[f"homeassistant/{component}/{node_id}/{key}/config"] = json.dumps(config)
    # The JSON schema turns on with a color and a brightness in one command, so one set_color() call; it reads its
    # state as a whole JSON object, without a template, so it has its own state topic.
    configs[f"homeassistant/light/{node_id}/light/config"] = json.dumps({
        "name": "Light",
        "unique_id": f"{node_id}_light",
        "schema": "json",
        "state_topic": f"{base}/light/state",
        "command_topic": f"{base}/light/set",
        "availability_topic": f"{base}/availability",
        "supported_color_modes": ["rgb"],
        "brightness": True,
        "brightness_scale": max(aula.BRIGHTNESS_LEVELS),
        "device": device,
    })
    return configs


def light_state(rgb: aula.Rgb | None, brightness: int | None = None) -> dict:
    """The light entity's JSON state: on while the keyboard shows one color (set_color()), off otherwise."""
    if rgb is None:
        return {"state": "OFF"}
    return {"state": "ON", "color_mode": "rgb", "color": dict(zip("rgb", rgb, strict=True)), "brightness": brightness}


def read_state(kb, full: bool) -> dict:
    """The entities' values in Home Assistant's form. `full` also reads the whole settings block (slow on Bluetooth)."""
    i = kb.info()
    state = {
        "connection": i["connection"],
        "battery": i["battery"],
        "cable": on_off(i["cable"]),
        "light_effect": aula.EFFECTS.get(i["light_effect"], str(i["light_effect"])),
        "polling_rate": None if i["polling_rate"] is None else str(i["polling_rate"]),
        "mac_mode": on_off(i["mac_mode"]),
        "low_latency": on_off(i["low_latency"]),
    }
    if full:
        s = kb.settings()
        effect = s.effects.get(s.light_effect)  # off and custom have no brightness or speed
        state.update(
            win_lock=on_off(s.win_lock),
            sleep_timer=None if s.sleep_timer is None else sleep_label(s.sleep_timer),
            brightness=effect and effect.brightness,
            speed=effect and effect.speed,
            light=light_state(kb.color(), s.effects[1].brightness),
        )
    elif i["light_effect"] != 1:
        state["light"] = light_state(None)  # without the settings block, "always on" keeps the last light state
    return state


def apply(kb, key: str, payload: str, tolerance: int = 0) -> dict:
    """Runs one Home Assistant command on the keyboard and returns the state it changed.
    Raises ValueError or KeyError for a payload the keyboard does not accept, before anything is written.
    A light color within `tolerance` of the shown one on every channel counts as the same color."""
    if key in SWITCHES:
        if payload not in ("ON", "OFF"):
            raise ValueError(f"expected ON or OFF, got {payload!r}")
        getattr(kb, SWITCHES[key])(payload == "ON")
        return {key: payload}
    if key == "light_effect":
        kb.set_light_effect(EFFECT_BY_NAME[payload])
        return {key: payload}
    if key == "polling_rate":
        kb.set_polling_rate(int(payload))
        return {key: payload}
    if key == "sleep_timer":
        kb.set_sleep_timer(SLEEP_BY_LABEL[payload])
        return {key: payload}
    if key in ("brightness", "speed"):
        level = int(float(payload))  # Home Assistant sends numbers as "5" or "5.0"
        getattr(kb, f"set_effect_{key}")(kb.info()["light_effect"], level)
        return {key: level}
    if key == "light":
        command = json.loads(payload)  # JSONDecodeError is a ValueError
        if not isinstance(command, dict) or command.get("state") not in ("ON", "OFF"):
            raise ValueError("expected a JSON object with state ON or OFF")
        if command["state"] == "OFF":
            kb.set_light_effect(0)
            return {"light": light_state(None), "light_effect": aula.EFFECTS[0]}
        color = command.get("color")
        brightness = command.get("brightness")
        rgb = (color["r"], color["g"], color["b"]) if color else None
        # Every write makes the keyboard's lights go dark for about a second, and tools such as Adaptive Lighting
        # resend the same light every minute: write only what changes. Reads do not blink.
        shown = kb.color()  # None unless the keyboard shows one color
        if shown is not None and (rgb is None or all(abs(a - b) <= tolerance for a, b in zip(rgb, shown, strict=True))):
            current = kb.settings().effects[1].brightness
            if brightness is None or brightness == current:
                log.debug("light already %s at brightness %s: nothing to write", shown, current)
                return {"light": light_state(shown, current), "light_effect": aula.EFFECTS[1]}
            kb.set_effect_brightness(1, brightness)  # one write, the color table stays as it is
            return {"light": light_state(shown, brightness), "light_effect": aula.EFFECTS[1]}
        rgb = rgb or kb.get_effect_color(1)  # on alone: last color
        kb.set_color(rgb, brightness)
        return {"light": light_state(tuple(rgb), brightness), "light_effect": aula.EFFECTS[1]}
    raise KeyError(key)


def serve(kb, client: mqtt.Client, commands: queue.Queue, base: str, interval: float, idle: float,
          tolerance: int = 0) -> None:
    """Publishes the keyboard's state every `interval` seconds and runs the commands in between. Every write stops the
    keyboard for about a second, so commands wait until no key was pressed for `idle` seconds. Returns only by
    raising AulaError when the keyboard stops answering."""
    full = kb.name != "Bluetooth"  # a Bluetooth read of the settings block takes seconds to minutes: read it once
    state = read_state(kb, full=True)
    log.info("keyboard connected over %s", kb.name)

    def publish():
        client.publish(f"{base}/state", json.dumps(state), retain=True)
        if "light" in state:
            client.publish(f"{base}/light/state", json.dumps(state["light"]), retain=True)

    pending: dict[str, str] = {}
    while True:
        publish()
        client.publish(f"{base}/availability", "online", retain=True)  # again after a broker reconnect
        deadline = time.monotonic() + interval
        while (left := deadline - time.monotonic()) > 0:
            wait = left
            if pending:
                typed = seconds_since_typing()
                if typed is None or typed >= idle:
                    for key, payload in pending.items():
                        try:
                            state.update(apply(kb, key, payload, tolerance))
                        except (ValueError, KeyError) as e:
                            log.warning("ignored %s = %r: %s", key, payload, e)
                    pending.clear()
                    if full:
                        state.update(read_state(kb, full=True))  # a new effect brings its own brightness and speed
                    publish()
                    continue
                wait = min(left, idle - typed)
                log.debug("typing: %d command(s) wait %.1f s", len(pending), wait)
            try:
                key, payload = commands.get(timeout=wait)
            except queue.Empty:
                continue
            queue_command(pending, key, payload)
        state.update(read_state(kb, full))


def main() -> None:
    p = argparse.ArgumentParser(prog="open-aula-f75-mqtt", description="AULA F75 to Home Assistant over MQTT")
    p.add_argument("--host", default=os.environ.get("MQTT_HOST", "localhost"), help="MQTT broker (env MQTT_HOST)")
    p.add_argument("--port", type=int, default=os.environ.get("MQTT_PORT"), help="env MQTT_PORT; 1883, 8883 with TLS")
    p.add_argument("--tls", action="store_true", default=os.environ.get("MQTT_TLS", "").lower() in ("1", "true", "yes"),
                   help="connect with TLS, verifying the broker against the system CAs (env MQTT_TLS=1)")
    p.add_argument("--ca-file", default=os.environ.get("MQTT_CA_FILE"),
                   help="CA certificate that signed the broker's certificate, for a self-signed broker; implies --tls "
                        "(env MQTT_CA_FILE)")
    p.add_argument("--username", default=os.environ.get("MQTT_USERNAME"), help="env MQTT_USERNAME")
    p.add_argument("--node-id", default="aula_f75", help="device id in Home Assistant and base topic")
    p.add_argument("--interval", type=float, default=60, help="seconds between state reads")
    p.add_argument("--color-tolerance", type=int, choices=range(256), metavar="0-255",
                   default=int(os.environ.get("AULA_COLOR_TOLERANCE", "8")),
                   help="a light color within this much of the shown one on every channel is not written, so small "
                        "steps such as Adaptive Lighting's add up first; 0 writes every change "
                        "(env AULA_COLOR_TOLERANCE)")
    p.add_argument("--idle", type=float, default=float(os.environ.get("AULA_IDLE", "5")),
                   help="seconds without a key press before a command is written, since a write stops the keyboard "
                        "for about a second; 0 writes at once (env AULA_IDLE)")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(message)s")
    base = args.node_id
    tls = args.tls or args.ca_file is not None
    port = args.port or (8883 if tls else 1883)

    commands: queue.Queue = queue.Queue()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"open-aula-f75-mqtt-{base}")
    if args.username:
        client.username_pw_set(args.username, os.environ.get("MQTT_PASSWORD"))  # env only: argv is visible in ps
    if tls:
        client.tls_set(ca_certs=args.ca_file)  # verifies the certificate and the host name; None = system CAs
    client.will_set(f"{base}/availability", "offline", retain=True)

    def on_connect(c, userdata, flags, reason, properties):
        if reason.is_failure:
            log.error("MQTT connection refused: %s", reason)
            return
        for topic, payload in discovery(args.node_id, base).items():
            c.publish(topic, payload, retain=True)
        c.subscribe(f"{base}/+/set")

    def on_message(c, userdata, msg):
        commands.put((msg.topic.split("/")[-2], msg.payload.decode(errors="replace")))

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(args.host, port)
    client.loop_start()  # paho's own thread; the keyboard is used only from this one
    try:
        while True:
            try:
                with aula.connect() as kb:
                    serve(kb, client, commands, base, args.interval, args.idle, args.color_tolerance)
            except aula.AulaError as e:
                log.info("keyboard unavailable (%s), retrying in %d s", e, RETRY_SECONDS)
                client.publish(f"{base}/availability", "offline", retain=True)
                time.sleep(RETRY_SECONDS)
    except KeyboardInterrupt:
        pass
    finally:
        info = client.publish(f"{base}/availability", "offline", retain=True)  # a clean disconnect skips the will
        if info.rc == mqtt.MQTT_ERR_SUCCESS:
            info.wait_for_publish(2)
        client.loop_stop()
        client.disconnect()
