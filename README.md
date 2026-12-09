<div align="center">
  <img src="./assets/banner.png" alt="Open AULA F75 MQTT: Home Assistant bridge for lighting, settings and battery, over MQTT" width="100%">
  <br><br>
  <a href="#compatibility-"><img src="https://img.shields.io/badge/macOS-tested-000000?style=flat-square&logo=apple&logoColor=white" alt="macOS"></a>
  <a href="#compatibility-"><img src="https://img.shields.io/badge/Windows%20%7C%20Linux-untested-lightgrey?style=flat-square" alt="Windows and Linux untested"></a>
  <a href="https://www.python.org"><img src="https://img.shields.io/badge/python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python"></a>
  <a href="https://www.home-assistant.io/integrations/mqtt/#mqtt-discovery"><img src="https://img.shields.io/badge/Home%20Assistant-MQTT%20discovery-18BCF2?style=flat-square&logo=homeassistant&logoColor=white" alt="Home Assistant MQTT discovery"></a>
  <a href="#usage-"><img src="https://img.shields.io/badge/MQTT-TLS-660066?style=flat-square&logo=mqtt&logoColor=white" alt="MQTT with TLS"></a>
  <a href="https://pypi.org/project/open-aula-f75-api/"><img src="https://img.shields.io/badge/open--aula--f75--api-0.2.0-A78BFA?style=flat-square&logo=pypi&logoColor=white" alt="Pinned to open-aula-f75-api 0.2.0"></a>
  <br>
  <a href="https://github.com/VoidElle/open-aula-f75-mqtt/stargazers"><img src="https://img.shields.io/github/stars/VoidElle/open-aula-f75-mqtt?style=flat-square" alt="stars"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/VoidElle/open-aula-f75-mqtt?style=flat-square" alt="license"></a>
  <a href="https://github.com/VoidElle/open-aula-f75-mqtt/commits/main"><img src="https://img.shields.io/github/last-commit/VoidElle/open-aula-f75-mqtt?style=flat-square" alt="last commit"></a>
</div>

> **Disclaimer:** this is an unofficial, community-developed project. It is not affiliated with, endorsed by, or supported by AULA or Epomaker. All product names and trademarks are the property of their respective owners. Use at your own risk.

Home Assistant bridge for the **AULA F75** keyboard. A small service runs on the computer the keyboard is connected to (USB, 2.4G dongle or Bluetooth), talks to it with [open-aula-f75-api](https://github.com/VoidElle/open-aula-f75-api) and publishes it through [MQTT discovery](https://www.home-assistant.io/integrations/mqtt/#mqtt-discovery). Home Assistant needs no custom integration: only the MQTT integration and a broker, such as the Mosquitto add-on.

## Entities ✨

| Entity | Type | What it does |
|---|---|---|
| 💡 Light | light | The whole keyboard in one color, with RGB and brightness from 1 to 9. On is the "always on" effect with its own color, off is the off effect. Any other effect shows as off. On without a color uses the last one |
| 🌈 Light effect | select | The 14 effects of the official driver, off and custom (per key) |
| 🔆 Effect brightness, Effect speed | number | Of the current effect: brightness 0 to 9, speed 1 to 4. Empty for off and custom |
| 🔋 Battery | sensor | Battery level in % |
| 🔌 Connection, USB cable | sensor, binary sensor | `USB`, `2.4G` or `Bluetooth`, and whether the cable is plugged in |
| ⏱️ Polling rate, Sleep timer | select | 250, 500 or 1000 Hz; 30 s to 60 min, or never |
| 🍎 macOS mode, Win key lock, Low latency | switch | On or off |

The keyboard is read every `--interval` seconds (60 by default) and after every command. When it stops answering (unplugged, asleep, out of range), the entities become unavailable and the bridge retries every 10 s.

## Compatibility 🧪

| Tested | Result |
|---|---|
| Every entity's read and write, on an AULA F75 over USB, macOS 27.2, Python 3.13 | Works, each change read back and restored |
| TLS against a local test server, with the right and a wrong CA | Connects; refuses the wrong CA |
| 2.4G dongle and Bluetooth | Not run through the bridge; the library supports both |
| End to end with a broker and Home Assistant | Not yet tested |

**Windows and Linux: untested.** The bridge is plain Python on top of the library, which uses hidapi. If you try it, please open an issue.

## Limitations (read this first) 🚨

- **Bluetooth is slow:** the whole settings block is read once at connection (seconds to minutes), then only the fast status every interval. Win key lock, sleep timer, brightness and speed changed from the keyboard itself show up only after a reconnect. Each write takes 13 to 72 s.
- **Brightness 0 of the light is out of reach:** Home Assistant reads brightness 0 as off, so the light goes from 1 to 9. The keyboard's minimum, 0, is still available from the Effect brightness entity.
- **Turning the light off stops any effect:** off is the off effect, also when another effect such as rainbow is shown.
- **TLS without client certificates:** the broker is verified, the bridge logs in with username and password only. Without `--tls` the password travels in clear text.

## Installation 📦

```sh
pip install git+https://github.com/VoidElle/open-aula-f75-mqtt
```

Python 3.10 or later. It installs [open-aula-f75-api](https://pypi.org/project/open-aula-f75-api/) 0.2.0 from PyPI, the version it is tested with: a new library release is adopted by a new release of the bridge. On Linux, add the udev rule from the library's [installation guide](https://github.com/VoidElle/open-aula-f75-api/blob/main/docs/installation.md).

> [!IMPORTANT]
> **macOS:** the Python binary that runs the bridge needs the Input Monitoring permission (System Settings, Privacy & Security, Input Monitoring). Without it, the bridge logs `found the keyboard but could not open it`. The permission is per binary: another Python, such as a different venv base or `uv run`, needs it again.

## Usage 🚀

```sh
export MQTT_HOST=homeassistant.local MQTT_USERNAME=aula MQTT_PASSWORD=...
open-aula-f75-mqtt --tls
```

The keyboard appears in Home Assistant as the **AULA F75** device, under Settings, Devices & services, MQTT.

| Option | Environment | Default |
|---|---|---|
| `--host` | `MQTT_HOST` | `localhost` |
| `--port` | `MQTT_PORT` | `1883`, or `8883` with TLS |
| `--username` | `MQTT_USERNAME` | none |
| | `MQTT_PASSWORD` | none: environment only, so it does not show in the process list |
| `--tls` | `MQTT_TLS=1` | off: connect with TLS, verifying the broker's certificate and host name against the system CAs |
| `--ca-file` | `MQTT_CA_FILE` | none: the CA that signed the broker's certificate, for a self-signed broker; implies `--tls` |
| `--node-id` | | `aula_f75`: device id in Home Assistant and base topic |
| `--interval` | | `60` seconds between reads |
| `-v` | | debug logging |

### Topics 📡

| Topic | Content |
|---|---|
| `<node-id>/state` | Every entity's value, as JSON, retained |
| `<node-id>/light/state` | The light's JSON state, retained |
| `<node-id>/availability` | `online` or `offline`, retained, also the MQTT last will |
| `<node-id>/<entity>/set` | Commands from Home Assistant |
| `homeassistant/<component>/<node-id>/<entity>/config` | Discovery configs, retained |

### Tests ✅

The tests run without a keyboard or a broker, against a fake keyboard:

```sh
pip install -e . pytest ruff
ruff check .
python -m pytest
```

## Contributing 🤝

Contributions are welcome.

- 🐛 **Report bugs** via [GitHub Issues](https://github.com/VoidElle/open-aula-f75-mqtt/issues), with the connection (USB, 2.4G or Bluetooth), the Home Assistant and broker versions, and the bridge's output with `-v`.
- 🧪 **Test other setups:** the 2.4G dongle, Bluetooth, Windows, Linux. Open an issue saying what worked and what did not.
- 🔧 **Submit PRs** via [GitHub Pull requests](https://github.com/VoidElle/open-aula-f75-mqtt/pulls). Run `ruff check .` and `python -m pytest` first; new behavior needs a test.
- ⌨️ **Keyboard protocol issues** belong to [open-aula-f75-api](https://github.com/VoidElle/open-aula-f75-api/issues).

## License 📄

Released under the [MIT License](LICENSE): you may use, copy, modify and distribute this bridge, also in commercial or closed-source projects, as long as you keep the copyright and license notice. It comes without any warranty: writing to the keyboard is at your own risk.
