import json

import open_aula_f75_api as aula
import pytest

from open_aula_f75_mqtt.bridge import SLEEP_BY_LABEL, apply, discovery, read_state, sleep_label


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
