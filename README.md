<div align="center">
  <img src="./assets/banner.png" alt="Open AULA F75 MQTT: MQTT bridge for lighting, settings and battery" width="100%">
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

MQTT bridge for the **AULA F75** keyboard. A small service runs on the computer the keyboard is connected to (USB, 2.4G dongle or Bluetooth), talks to it with [open-aula-f75-api](https://github.com/VoidElle/open-aula-f75-api) and exposes its lighting, settings and battery over MQTT: plain JSON state topics and command topics, so it should work with any broker and any platform or client that speaks MQTT.

**Home Assistant** is the example used throughout this README: the bridge also publishes [MQTT discovery](https://www.home-assistant.io/integrations/mqtt/#mqtt-discovery) configs, so there the keyboard shows up on its own, with no custom integration, only the MQTT integration and a broker such as the Mosquitto add-on. Elsewhere, use the [topics](#topics-) directly; the discovery configs are retained messages that other platforms can ignore.

## Entities ✨

| Entity | Type | What it does |
|---|---|---|
| 💡 Light | light | The whole keyboard in one color, with RGB and brightness from 1 to 9. On is the "always on" effect with its own color, off is the off effect. Any other effect, and "always on" in its built-in colors, shows as off. On without a color uses the last one |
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
| End to end over USB on macOS, Python 3.15, with the Mosquitto add-on and Home Assistant, run by launchd at login | Works |

**Windows and Linux: untested.** The bridge is plain Python on top of the library, which uses hidapi. If you try it, please open an issue.

## Limitations (read this first) 🚨

- **Bluetooth is slow:** the whole settings block is read once at connection (seconds to minutes), then only the fast status every interval. Win key lock, sleep timer, brightness and speed changed from the keyboard itself show up only after a reconnect. Each write takes 13 to 72 s.
- **Brightness 0 of the light is out of reach:** Home Assistant reads brightness 0 as off, so the light goes from 1 to 9. The keyboard's minimum, 0, is still available from the Effect brightness entity.
- **Turning the light off stops any effect:** off is the off effect, also when another effect such as rainbow is shown.
- **Every write stops the keyboard for about a second:** on each write, whatever it changes and even when the data is the same, the keyboard turns its lights off and drops key presses for about a second. So the bridge holds commands until no key was pressed for `--idle` seconds (5 by default, see [Waiting for typing to stop](#waiting-for-typing-to-stop-)), keeps only the last command of each entity, and writes only what changes: a light command that repeats the shown color and brightness, as Adaptive Lighting sends every cycle, writes nothing, and so does a color within `--color-tolerance` of the shown one. While a command waits, Home Assistant shows the old state. With Adaptive Lighting, a long `interval` in a separate instance for the keyboard's light writes even less often.
- **TLS without client certificates:** the broker is verified, the bridge logs in with username and password only. Without `--tls` the password travels in clear text.

## Installation 📦

```sh
pip install git+https://github.com/VoidElle/open-aula-f75-mqtt
```

Python 3.10 or later. It installs [open-aula-f75-api](https://pypi.org/project/open-aula-f75-api/) 0.2.0 from PyPI, the version it is tested with: a new library release is adopted by a new release of the bridge. On Linux, add the udev rule from the library's [installation guide](https://github.com/VoidElle/open-aula-f75-api/blob/main/docs/installation.md).

> [!IMPORTANT]
> **macOS:** the Python binary that runs the bridge needs two permissions, in System Settings, Privacy & Security:
> - **Input Monitoring**, to open the keyboard. Without it, the bridge logs `found the keyboard but could not open it`.
> - **Local Network**, to reach a broker on your network when the bridge runs outside a terminal (such as [at login](#run-at-login-macos-)). Without it, the connection fails with `OSError: [Errno 65] No route to host`. Python shows up in the list after the first failed attempt.
>
> Run from a terminal, macOS checks the terminal app's permissions instead, so a bridge that works there can still fail at login. The permissions are per binary: another Python, such as a different venv base or `uv run`, needs them again. The list wants the real binary, not the venv's link: `open -R "$(readlink -f ~/.venvs/aula-f75/bin/python)"` shows it in Finder, to drag into the list.

### Broker 🔐

With the Mosquitto add-on, give the bridge its own login: in Settings, Apps, Mosquitto broker, Configuration, add it under Logins, then save and restart the add-on.

```yaml
logins:
  - username: aula
    password: <a password of its own>
```

## Usage 🚀

```sh
export MQTT_HOST=homeassistant.local MQTT_USERNAME=aula MQTT_PASSWORD=...
open-aula-f75-mqtt --tls
```

In Home Assistant, the keyboard appears as the **AULA F75** device, under Settings, Devices & services, MQTT.

| Option | Environment | Default |
|---|---|---|
| `--host` | `MQTT_HOST` | `localhost` |
| `--port` | `MQTT_PORT` | `1883`, or `8883` with TLS |
| `--username` | `MQTT_USERNAME` | none |
| | `MQTT_PASSWORD` | none: environment only, so it does not show in the process list |
| `--tls` | `MQTT_TLS=1` | off: connect with TLS, verifying the broker's certificate and host name against the system CAs |
| `--ca-file` | `MQTT_CA_FILE` | none: the CA that signed the broker's certificate, for a self-signed broker; implies `--tls` |
| `--node-id` | | `aula_f75`: base topic, and device id in Home Assistant |
| `--interval` | | `60` seconds between reads |
| `--color-tolerance` | `AULA_COLOR_TOLERANCE` | `8`: a light color within this much of the shown one on every channel (0 to 255) is not written, so small steps such as Adaptive Lighting's add up first; `0` writes every change |
| `--idle` | `AULA_IDLE` | `5` seconds without a key press before a command is written; `0` writes at once |
| `-v` | | debug logging |

### Run at login (macOS) 🔁

A LaunchAgent starts the bridge at login and restarts it if it stops. With the bridge in a venv at `~/.venvs/aula-f75`:

```sh
read -s PW   # the MQTT password
PLIST=~/Library/LaunchAgents/com.voidelle.aula-f75-mqtt.plist
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.voidelle.aula-f75-mqtt</string>
  <key>ProgramArguments</key><array>
    <string>$HOME/.venvs/aula-f75/bin/open-aula-f75-mqtt</string>
  </array>
  <key>EnvironmentVariables</key><dict>
    <key>MQTT_HOST</key><string>homeassistant.local</string>
    <key>MQTT_USERNAME</key><string>aula</string>
    <key>MQTT_PASSWORD</key><string>$PW</string>
    <key>AULA_IDLE</key><string>10</string>
    <key>AULA_COLOR_TOLERANCE</key><string>8</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/aula-f75-mqtt.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/aula-f75-mqtt.log</string>
</dict></plist>
EOF
chmod 600 "$PLIST"; unset PW   # the password is in the file: readable by you only
launchctl bootstrap gui/$(id -u) "$PLIST"
```

The password must not contain `&` or `<`, which would break the XML. `AULA_IDLE` and `AULA_COLOR_TOLERANCE` are optional: leave them out for the defaults (5 s, 8). The log is in `~/Library/Logs/aula-f75-mqtt.log`. Stop the terminal copy first: two bridges with the same `--node-id` push each other off the broker.

| To | Run |
|---|---|
| Restart, such as after an update | `launchctl kickstart -k gui/$(id -u)/com.voidelle.aula-f75-mqtt` |
| Stop until the next login | `launchctl bootout gui/$(id -u)/com.voidelle.aula-f75-mqtt` |
| Keep it from starting at login | `launchctl disable gui/$(id -u)/com.voidelle.aula-f75-mqtt` |
| Load it again | `launchctl enable gui/$(id -u)/com.voidelle.aula-f75-mqtt`, then the `bootstrap` above |

To update the bridge: `~/.venvs/aula-f75/bin/pip install --force-reinstall --no-deps git+https://github.com/VoidElle/open-aula-f75-mqtt`, then restart it.

### Waiting for typing to stop ⌨️

| System | How the bridge knows you are typing |
|---|---|
| macOS | Seconds since the last key press, on any keyboard (CoreGraphics). Tested |
| Windows | Seconds since the last keyboard or mouse input of the session (`GetLastInputInfo`): mouse use also holds commands. Run the bridge in your session, for example from Task Scheduler at log on, not as a service, which sees no input. Untested |
| Linux | Key presses read from `/dev/input/event*`, on X11, Wayland and the console. The user needs read access to those devices, usually by joining the `input` group (`sudo usermod -aG input $USER`, then log in again); that access also allows reading every key typed, and the bridge keeps only the time of the last one. Without it, the bridge logs a warning and writes at once. Untested on a Linux machine |

### Topics 📡

| Topic | Content |
|---|---|
| `<node-id>/state` | Every entity's value, as JSON, retained |
| `<node-id>/light/state` | The light's JSON state, retained |
| `<node-id>/availability` | `online` or `offline`, retained, also the MQTT last will |
| `<node-id>/<entity>/set` | Commands: the same values the state shows, the light as JSON (`{"state": "ON", "color": {"r": 255, "g": 0, "b": 0}, "brightness": 7}`) |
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

- 🐛 **Report bugs** via [GitHub Issues](https://github.com/VoidElle/open-aula-f75-mqtt/issues), with the connection (USB, 2.4G or Bluetooth), the broker and platform (such as Home Assistant) with their versions, and the bridge's output with `-v`.
- 🧪 **Test other setups:** the 2.4G dongle, Bluetooth, Windows, Linux. Open an issue saying what worked and what did not.
- 🔧 **Submit PRs** via [GitHub Pull requests](https://github.com/VoidElle/open-aula-f75-mqtt/pulls). Run `ruff check .` and `python -m pytest` first; new behavior needs a test.
- ⌨️ **Keyboard protocol issues** belong to [open-aula-f75-api](https://github.com/VoidElle/open-aula-f75-api/issues).

## License 📄

Released under the [MIT License](LICENSE): you may use, copy, modify and distribute this bridge, also in commercial or closed-source projects, as long as you keep the copyright and license notice. It comes without any warranty: writing to the keyboard is at your own risk.
