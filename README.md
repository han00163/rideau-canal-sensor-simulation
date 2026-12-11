# Rideau Canal Skateway – Sensor Simulator

Part of the CST8916 final project: a real-time monitoring system for the Rideau Canal Skateway.
- Main documentation repository: [rideau-canal-monitoring](https://github.com/han00163/rideau-canal-monitoring)
- Web dashboard: [rideau-canal-dashboard](https://github.com/han00163/rideau-canal-dashboard)

## 1. Overview

### What the simulator does
It acts as three IoT sensors, one at each skateway location:

| Device ID (IoT Hub) | Location | Typical conditions |
|---|---|---|
| `dows-lake` | Dow's Lake | Thick ice, cold surface → usually **Safe** |
| `fifth-avenue` | Fifth Avenue | Moderate ice, surface near −1 °C → usually **Caution** |
| `nac` | NAC | Thinner ice, surface near 0 °C → mostly **Unsafe**, sometimes Caution |

Every 10 seconds each device sends one JSON reading to Azure IoT Hub with ice thickness, surface temperature, snow accumulation and external temperature. Values change gradually: each one takes a small random step and is pulled back toward the location's baseline, so the data looks like slowly changing ice and weather rather than random noise. Azure Stream Analytics then aggregates the readings into 5-minute windows and decides each location's safety status (see the [main documentation](https://github.com/han00163/rideau-canal-monitoring)).

### Technologies used
- Python 3.12
- [Azure IoT Device SDK for Python](https://pypi.org/project/azure-iot-device/) (`azure-iot-device`) – one `IoTHubDeviceClient` per device
- `python-dotenv` – loads device connection strings from a local `.env` file

## 2. Prerequisites
- Python 3.10 or later (3.12 recommended)
- An Azure IoT Hub with three registered devices: `dows-lake`, `fifth-avenue`, `nac` (symmetric key authentication)
- Each device's **primary connection string** (IoT Hub → Device management → Devices → device → Primary connection string)

## 3. Installation

Windows PowerShell:
```powershell
git clone https://github.com/han00163/rideau-canal-sensor-simulation.git
cd rideau-canal-sensor-simulation
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

macOS / Linux:
```bash
git clone https://github.com/han00163/rideau-canal-sensor-simulation.git
cd rideau-canal-sensor-simulation
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 4. Configuration

1. Copy `.env.example` to `.env` (PowerShell: `Copy-Item .env.example .env`).
2. Paste each device's primary connection string:
   ```
   DOWS_LAKE_CONN_STR=HostName=<hub>.azure-devices.net;DeviceId=dows-lake;SharedAccessKey=...
   FIFTH_AVENUE_CONN_STR=HostName=<hub>.azure-devices.net;DeviceId=fifth-avenue;SharedAccessKey=...
   NAC_CONN_STR=HostName=<hub>.azure-devices.net;DeviceId=nac;SharedAccessKey=...
   ```
3. `.env` is listed in `.gitignore` and must never be committed.

Optional: `config/sensor_config.json` sets the send interval, each location's baseline values and how much the values drift (`step` = largest random change per reading, `pull` = how strongly values return to the baseline, `min`/`max` = limits).

## 5. Usage

```bash
python sensor_simulator.py                 # send every 10 s until Ctrl+C
python sensor_simulator.py --duration 30   # send for 30 minutes, then stop
python sensor_simulator.py --dry-run       # print readings without sending anything
```

| Option | Meaning |
|---|---|
| `--duration MINUTES` | Stop after this many minutes |
| `--count N` | Stop after N messages in total |
| `--interval SECONDS` | Change the interval (default 10) |
| `--seed N` | Repeatable random values |
| `--dry-run` | Test without Azure; no connection strings needed |
| `--config PATH` | Use another config file |

Sample console output (`--dry-run --seed 1`):
```
Simulating 3 devices every 10 s, DRY RUN (nothing is sent). Press Ctrl+C to stop.
2026-12-10T23:57:34Z  Dow's Lake    ice  32.7 cm  surface  -5.7 C  snow  4.3 cm  ext  -9.3 C  [Safe]
2026-12-10T23:57:34Z  Fifth Avenue  ice  27.5 cm  surface  -1.3 C  snow  7.2 cm  ext  -2.7 C  [Caution]
2026-12-10T23:57:34Z  NAC           ice  24.7 cm  surface  -0.3 C  snow 10.4 cm  ext   0.9 C  [Unsafe]
```
The status in brackets is for the console only. The official safety status is calculated by Stream Analytics from the 5-minute averages.

**IoT Hub Free tier:** 3 devices × 6 messages/minute = 1,080 messages per hour, so the 8,000 messages/day limit allows about 7 hours of running per day. 

## 6. Code Structure

```
rideau-canal-sensor-simulation/
├── sensor_simulator.py      # Main simulation script
├── config/
│   └── sensor_config.json   # Interval, per-location baselines, drift rules
├── requirements.txt         # Python dependencies
├── .env.example             # Template for device connection strings
└── .gitignore
```

Key parts of `sensor_simulator.py`:

| Function / class | Purpose |
|---|---|
| `SimulatedSensor` | Holds one location's current values; `next_reading()` moves each value one step (mean-reverting random walk) and returns the reading as a dictionary |
| `connect_clients()` | Checks the three connection strings and connects one `IoTHubDeviceClient` per device |
| `send_reading()` | Sends a reading as a UTF-8 JSON `Message` with `content_type = application/json` |
| `run()` | Main loop: every interval, creates and sends a reading for each device; keeps a fixed 10-second rhythm; shuts the clients down cleanly on Ctrl+C or when `--duration`/`--count` is reached |
| `local_status()` | Applies the safety rule to a single reading for the console log |

## 7. Sensor Data Format

### JSON schema
| Field | Type | Unit | Description |
|---|---|---|---|
| `location` | string | – | `dows-lake`, `fifth-avenue` or `nac`. Used as the Cosmos DB partition key, so it has no spaces or apostrophes |
| `timestamp` | string | UTC, ISO 8601 | Time the reading was taken, e.g. `2026-12-10T23:57:34Z`. Stream Analytics uses it with `TIMESTAMP BY` |
| `iceThickness` | number | cm | Ice thickness (1 decimal) |
| `surfaceTemperature` | number | °C | Ice surface temperature |
| `snowAccumulation` | number | cm | Snow on the ice |
| `externalTemperature` | number | °C | Air temperature |

### Example message
```json
{
  "location": "dows-lake",
  "timestamp": "2026-12-10T23:57:34Z",
  "iceThickness": 32.7,
  "surfaceTemperature": -5.7,
  "snowAccumulation": 4.3,
  "externalTemperature": -9.3
}
```

## 8. Troubleshooting

| Problem | Fix |
|---|---|
| `Missing device connection string(s): ...` | `.env` is missing or a variable name is wrong. Copy `.env.example` to `.env` and fill in all three values |
| `Could not connect dows-lake (ValueError)` | The value isn't a full device connection string. Copy the **Primary connection string** of the *device*, not the hub's |
| `Could not connect ... (ConnectionFailedError)` | Check internet access, that the device is **Enabled** in IoT Hub, and that the hub name in the string is right. Port 8883 (MQTT) must not be blocked; on a restricted network try another network |
| Messages stop after a few hours, errors mention quota | The Free tier's 8,000 messages/day was reached. It resets daily (UTC) |
| No data in IoT Hub metrics | Metrics lag by a few minutes; check *Overview → Device to cloud messages* or *Monitoring → Metrics → Telemetry messages sent* |
| `Activate.ps1 cannot be loaded` (PowerShell) | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once |

## AI Tools Disclosure
- **Tool:** Claude (Anthropic)
- **Purpose:** Drafting the simulator code, configuration and this README
- **Extent:** the code and this README were drafted with AI assistance, then reviewed, run and tested by me (dry runs, a 5-minute test that delivered all 90 messages, and live runs feeding Stream Analytics). 
