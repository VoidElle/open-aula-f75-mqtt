"""Bridge between the AULA F75 and Home Assistant: publishes it through MQTT discovery and applies commands."""

import argparse
import json
import logging
import os
import queue
import time

import open_aula_f75_api as aula
import paho.mqtt.client as mqtt

log = logging.getLogger("open_aula_f75_mqtt")

RETRY_SECONDS = 10  # wait before reopening the keyboard after it was lost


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


def apply(kb, key: str, payload: str) -> dict:
    """Runs one Home Assistant command on the keyboard and returns the state it changed.
    Raises ValueError or KeyError for a payload the keyboard does not accept, before anything is written."""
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
        if shown is not None and rgb in (None, shown):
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


def serve(kb, client: mqtt.Client, commands: queue.Queue, base: str, interval: float) -> None:
    """Publishes the keyboard's state every `interval` seconds and runs the commands in between. Returns only by
    raising AulaError when the keyboard stops answering."""
    full = kb.name != "Bluetooth"  # a Bluetooth read of the settings block takes seconds to minutes: read it once
    state = read_state(kb, full=True)
    log.info("keyboard connected over %s", kb.name)

    def publish():
        client.publish(f"{base}/state", json.dumps(state), retain=True)
        if "light" in state:
            client.publish(f"{base}/light/state", json.dumps(state["light"]), retain=True)

    while True:
        publish()
        client.publish(f"{base}/availability", "online", retain=True)  # again after a broker reconnect
        deadline = time.monotonic() + interval
        while (left := deadline - time.monotonic()) > 0:
            try:
                key, payload = commands.get(timeout=left)
            except queue.Empty:
                break
            try:
                state.update(apply(kb, key, payload))
            except (ValueError, KeyError) as e:
                log.warning("ignored %s = %r: %s", key, payload, e)
                continue
            if full:
                state.update(read_state(kb, full=True))  # a new effect brings its own brightness and speed
            publish()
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
                    serve(kb, client, commands, base, args.interval)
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
