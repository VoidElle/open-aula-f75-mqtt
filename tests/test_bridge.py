import json

import open_aula_f75_api as aula
import pytest

from open_aula_f75_mqtt.bridge import SLEEP_BY_LABEL, apply, discovery, queue_command, read_state, sleep_label


class FakeKeyboard:
    name = "USB"

    def __init__(self):
        self.calls = []
        self.effect = 3

    def info(self):
        return {"connection": "USB", "battery": 80, "battery_status": 0x10, "cable": True, "mac_mode": True,
                "polling_rate": 1000, "low_latency": False, "light_effect": self.effect}

    def settings(self):
        effects = {code: aula.EffectSettings(5, 2, 7) for code in aula.EFFECTS if code not in (0, 277)}
        return aula.Settings(True, 1000, False, self.effect, False, 600, effects)

    def color(self):
        return (1, 2, 3) if self.effect == 1 else None

    def get_effect_color(self, effect):
        return (1, 2, 3)

    def __getattr__(self, name):
        if not name.startswith("set_"):
            raise AttributeError(name)
        return lambda *args: self.calls.append((name, *args))


def test_sleep_labels():
    assert [sleep_label(s) for s in (0, 30, 90, 600)] == ["never", "30 s", "90 s", "10 min"]
    assert list(SLEEP_BY_LABEL)[-1] == "never"
    assert set(SLEEP_BY_LABEL.values()) == set(aula.SLEEP_TIMES)


def test_discovery_topics_and_commands():
    configs = {topic: json.loads(payload) for topic, payload in discovery("aula_f75", "aula_f75").items()}
    battery = configs["homeassistant/sensor/aula_f75/battery/config"]
    assert battery["state_topic"] == "aula_f75/state" and "command_topic" not in battery
    effect = configs["homeassistant/select/aula_f75/light_effect/config"]
    assert effect["command_topic"] == "aula_f75/light_effect/set"
    assert effect["options"] == list(aula.EFFECTS.values())
    assert len({c["unique_id"] for c in configs.values()}) == len(configs)
    light = configs["homeassistant/light/aula_f75/light/config"]
    assert (light["schema"], light["state_topic"], light["brightness_scale"]) == ("json", "aula_f75/light/state", 9)


def test_read_state():
    kb = FakeKeyboard()
    assert read_state(kb, full=False) == {"connection": "USB", "battery": 80, "cable": "ON", "light_effect": "rainbow",
                                          "polling_rate": "1000", "mac_mode": "ON", "low_latency": "OFF",
                                          "light": {"state": "OFF"}}
    full = read_state(kb, full=True)
    assert (full["win_lock"], full["sleep_timer"], full["brightness"], full["speed"]) == ("OFF", "10 min", 5, 2)
    kb.effect = 277  # custom: no brightness or speed
    assert read_state(kb, full=True)["brightness"] is None


def test_apply():
    kb = FakeKeyboard()
    assert apply(kb, "win_lock", "ON") == {"win_lock": "ON"}
    assert apply(kb, "light_effect", "breathing") == {"light_effect": "breathing"}
    assert apply(kb, "sleep_timer", "never") == {"sleep_timer": "never"}
    assert apply(kb, "polling_rate", "500") == {"polling_rate": "500"}
    assert apply(kb, "brightness", "9.0") == {"brightness": 9}
    assert kb.calls == [("set_win_lock", True), ("set_light_effect", 2), ("set_sleep_timer", 0),
                        ("set_polling_rate", 500), ("set_effect_brightness", 3, 9)]
    for key, payload in [("win_lock", "maybe"), ("light_effect", "disco"), ("factory_reset", "ON")]:
        with pytest.raises((ValueError, KeyError)):
            apply(kb, key, payload)
    assert len(kb.calls) == 5  # nothing written for a rejected payload


def test_light_state():
    kb = FakeKeyboard()
    assert read_state(kb, full=True)["light"] == {"state": "OFF"}
    assert read_state(kb, full=False)["light"] == {"state": "OFF"}  # another effect: off without the full read
    kb.effect = 1
    assert read_state(kb, full=True)["light"] == {"state": "ON", "color_mode": "rgb",
                                                  "color": {"r": 1, "g": 2, "b": 3}, "brightness": 5}
    assert "light" not in read_state(kb, full=False)  # "always on" without the settings block: keep the last state


def test_apply_light():
    kb = FakeKeyboard()
    on = apply(kb, "light", '{"state": "ON", "color": {"r": 255, "g": 0, "b": 0}, "brightness": 7}')
    assert on == {"light": {"state": "ON", "color_mode": "rgb", "color": {"r": 255, "g": 0, "b": 0}, "brightness": 7},
                  "light_effect": "always on"}
    apply(kb, "light", '{"state": "ON"}')  # on alone: the last color, brightness unchanged
    assert apply(kb, "light", '{"state": "OFF"}') == {"light": {"state": "OFF"}, "light_effect": "off"}
    assert kb.calls == [("set_color", (255, 0, 0), 7), ("set_color", (1, 2, 3), None), ("set_light_effect", 0)]
    for payload in ["not json", '"ON"', '{"state": "DIM"}', '{"state": "ON", "color": {"r": 1}}']:
        with pytest.raises((ValueError, KeyError)):
            apply(kb, "light", payload)
    assert len(kb.calls) == 3


def test_apply_light_writes_only_changes():
    kb = FakeKeyboard()
    kb.effect = 1  # one color shown: (1, 2, 3) at brightness 5
    same = '{"state": "ON", "color": {"r": 1, "g": 2, "b": 3}, "brightness": 5}'
    assert apply(kb, "light", same)["light"] == {"state": "ON", "color_mode": "rgb",
                                                 "color": {"r": 1, "g": 2, "b": 3}, "brightness": 5}
    apply(kb, "light", '{"state": "ON", "color": {"r": 1, "g": 2, "b": 3}}')
    apply(kb, "light", '{"state": "ON"}')
    assert kb.calls == []  # what the keyboard already shows: no write, so no blink
    assert apply(kb, "light", '{"state": "ON", "brightness": 8}')["light"]["brightness"] == 8
    apply(kb, "light", '{"state": "ON", "color": {"r": 1, "g": 2, "b": 3}, "brightness": 2}')
    apply(kb, "light", '{"state": "ON", "color": {"r": 9, "g": 2, "b": 3}, "brightness": 5}')
    assert kb.calls == [("set_effect_brightness", 1, 8), ("set_effect_brightness", 1, 2),
                        ("set_color", (9, 2, 3), 5)]



def test_apply_light_color_tolerance():
    kb = FakeKeyboard()
    kb.effect = 1  # one color shown: (1, 2, 3) at brightness 5
    near = '{"state": "ON", "color": {"r": 9, "g": 0, "b": 3}}'  # 8 and 2 away
    assert apply(kb, "light", near, tolerance=8)["light"]["color"] == {"r": 1, "g": 2, "b": 3}  # reports the shown
    assert kb.calls == []
    apply(kb, "light", '{"state": "ON", "color": {"r": 10, "g": 2, "b": 3}}', tolerance=8)  # 9 away: written
    apply(kb, "light", '{"state": "ON", "color": {"r": 9, "g": 0, "b": 3}, "brightness": 7}', tolerance=8)
    apply(kb, "light", near)  # tolerance 0: every change is written
    assert kb.calls == [("set_color", (10, 2, 3), None), ("set_effect_brightness", 1, 7),
                        ("set_color", (9, 0, 3), None)]


def test_queue_command():
    pending = {}
    queue_command(pending, "win_lock", "ON")
    queue_command(pending, "light", '{"state": "ON", "color": {"r": 1, "g": 2, "b": 3}}')
    queue_command(pending, "win_lock", "OFF")  # the last one wins, in the order it arrived
    queue_command(pending, "light", '{"state": "ON", "brightness": 4}')  # merges: keeps the color
    assert list(pending) == ["win_lock", "light"] and pending["win_lock"] == "OFF"
    assert json.loads(pending["light"]) == {"state": "ON", "color": {"r": 1, "g": 2, "b": 3}, "brightness": 4}
    queue_command(pending, "light", '{"state": "OFF"}')
    assert json.loads(pending["light"]) == {"state": "OFF"}
    queue_command(pending, "light", "not json")  # kept as it is, refused by apply() later
    assert pending["light"] == "not json"


def test_serve_waits_for_typing_to_stop(monkeypatch):
    import queue

    from open_aula_f75_mqtt import bridge

    typed = iter([0.5, 1.0, 9.0])  # seconds since the last key: typing, typing, idle
    monkeypatch.setattr(bridge, "seconds_since_typing", lambda: next(typed, 9.0))

    class Client:
        def publish(self, topic, payload, retain=False):
            pass

    class Keyboard(FakeKeyboard):
        reads = 0

        def info(self):
            self.reads += 1
            if self.reads > 6:
                raise aula.AulaError("stop the test")  # serve() returns only by raising
            return super().info()

    kb, commands = Keyboard(), queue.Queue()
    commands.put(("win_lock", "ON"))
    commands.put(("win_lock", "OFF"))
    with pytest.raises(aula.AulaError):
        bridge.serve(kb, Client(), commands, "aula_f75", interval=0.3, idle=2)
    assert kb.calls == [("set_win_lock", False)]  # written once, after typing stopped, only the last command


def press(kind=1, code=30, value=1):
    from open_aula_f75_mqtt.bridge import _EVENT

    return _EVENT.pack(0, 0, kind, code, value)


def test_key_pressed():
    from open_aula_f75_mqtt.bridge import key_pressed

    sync = press(kind=0, code=0, value=0)
    assert key_pressed(sync + press())  # key A down, after a sync event
    assert key_pressed(press(value=2))  # auto-repeat
    assert not key_pressed(press(value=0))  # release
    assert not key_pressed(press(code=0x110))  # left mouse button
    assert not key_pressed(press(kind=2, code=0, value=5) + sync)  # mouse motion


def test_key_watch_reads_devices(monkeypatch, tmp_path):
    import os
    import time

    from open_aula_f75_mqtt import bridge

    fifo = tmp_path / "event0"
    os.mkfifo(fifo)
    monkeypatch.setattr(bridge.glob, "glob", lambda pattern: [str(fifo)])
    watch = bridge._KeyWatch()
    assert list(watch.fds) == [str(fifo)]
    watch.start()
    before = watch.last
    writer = os.open(fifo, os.O_WRONLY)
    os.write(writer, press())
    deadline = time.monotonic() + 2
    while watch.last == before and time.monotonic() < deadline:
        time.sleep(0.01)
    assert watch.last > before
    os.close(writer)  # end of file, like an unplugged device: dropped
    while watch.fds and time.monotonic() < deadline + 2:
        time.sleep(0.01)
    assert not watch.fds
