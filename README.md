# open-aula-f75-mqtt
🏠 Home Assistant bridge for the AULA F75 keyboard over MQTT: lighting, settings and battery as entities

> **Disclaimer:** this is an unofficial, community-developed project. It is not affiliated with, endorsed by, or supported by AULA or Epomaker. Use at your own risk.

A small service that runs on the computer the keyboard is connected to (USB, 2.4G dongle or Bluetooth), talks to it with [open-aula-f75-api](https://github.com/VoidElle/open-aula-f75-api) and publishes it to Home Assistant through [MQTT discovery](https://www.home-assistant.io/integrations/mqtt/#mqtt-discovery). No custom integration is needed in Home Assistant, only the MQTT integration and a broker.

## Entities

| Entity | Type | Notes |
|---|---|---|
| Battery | sensor | % |
| Connection | sensor | `USB`, `2.4G` or `Bluetooth` |
| USB cable | binary sensor | plugged in or not |
| Light | light | the whole keyboard in one color (RGB and brightness 1–9): on is the "always on" effect with its own color, off is the off effect; any other effect shows as off. On without a color uses the last one |
| Light effect | select | the 14 effects, off and custom (per key) |
| Effect brightness, Effect speed | number | of the current effect (0–9, 1–4); empty for off and custom |
| Polling rate | select | 250, 500, 1000 Hz |
| Sleep timer | select | 30 s to 60 min, or never |
| macOS mode, Win key lock, Low latency | switch | |

The keyboard is read every `--interval` seconds (default 60) and after every command. When it stops answering (unplugged, asleep, out of range), the entities become unavailable and the bridge retries every 10 s.

## Installation

```sh
pip install git+https://github.com/VoidElle/open-aula-f75-mqtt
```

Python 3.10 or later. On Linux, see the udev rule in the library's [installation guide](https://github.com/VoidElle/open-aula-f75-api/blob/main/docs/installation.md).

**macOS:** the Python binary that runs the bridge needs Input Monitoring permission (System Settings → Privacy & Security → Input Monitoring). Without it, opening the keyboard fails with `OSError: open failed`. The permission is per binary: a different Python (another venv base, `uv run`) needs it again.

## Usage

```sh
export MQTT_HOST=homeassistant.local MQTT_USERNAME=aula MQTT_PASSWORD=...
open-aula-f75-mqtt
```

| Option | Environment | Default |
|---|---|---|
| `--host` | `MQTT_HOST` | `localhost` |
| `--port` | `MQTT_PORT` | `1883`, or `8883` with TLS |
| `--username` | `MQTT_USERNAME` | none |
| `--tls` | `MQTT_TLS=1` | off: connect with TLS, verifying the broker's certificate and host name against the system CAs |
| `--ca-file` | `MQTT_CA_FILE` | none: the CA that signed the broker's certificate, for a self-signed broker; implies `--tls` |
| | `MQTT_PASSWORD` | none (environment only, so it does not show in the process list) |
| `--node-id` | | `aula_f75`: device id in Home Assistant and base topic |
| `--interval` | | `60` seconds |
| `-v` | | debug logging |

Topics: `<node-id>/state` (JSON, retained), `<node-id>/availability` (`online`/`offline`, retained, also the MQTT will), `<node-id>/light/state` (the light's JSON state), `<node-id>/<entity>/set` for commands, and the discovery configs under `homeassistant/`.

## Limitations

- **Bluetooth is slow:** the whole settings block is read once at connection (seconds to minutes), then only the fast status every interval. Win key lock, sleep timer, brightness and speed changed from the keyboard itself show up only after a reconnect. Each write takes 13–72 s.
- **TLS without client certificates:** the broker is verified, the bridge logs in with username and password only. Without `--tls` the password travels in clear text.
- Not yet tested end to end with a broker and Home Assistant.

## License

MIT, see [LICENSE](LICENSE).
