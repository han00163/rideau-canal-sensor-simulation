# AI disclosure: drafted with help from Claude (Anthropic); reviewed and tested by the student.
"""Rideau Canal Skateway IoT sensor simulator (CST8916 final project).

Simulates three IoT devices, one per skateway location (Dow's Lake, Fifth
Avenue, NAC). Every interval (10 seconds by default) each device sends one JSON
reading to Azure IoT Hub:

    {
      "location": "dows-lake",
      "timestamp": "2026-12-10T23:40:10Z",
      "iceThickness": 33.1,          # cm
      "surfaceTemperature": -5.8,    # degrees C
      "snowAccumulation": 4.2,       # cm
      "externalTemperature": -8.9    # degrees C
    }

"location" is a short id with no spaces or apostrophes because Stream Analytics
copies it into the Cosmos DB partition key (/location) and the document id
({location}-{timestamp}). The dashboard turns it into a display name.

Usage:
    python sensor_simulator.py                 # send until Ctrl+C
    python sensor_simulator.py --duration 30   # send for 30 minutes, then stop
    python sensor_simulator.py --dry-run       # print readings, send nothing
"""

import argparse
import json
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

DEFAULT_CONFIG = Path(__file__).parent / "config" / "sensor_config.json"
FIELDS = ("iceThickness", "surfaceTemperature", "snowAccumulation", "externalTemperature")


def load_config(path):
    """Read the device list, baselines and drift settings from JSON."""
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def utc_timestamp():
    """Current UTC time as ISO 8601 with a Z suffix, e.g. 2026-12-10T23:40:10Z."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class SimulatedSensor:
    """One location's sensor. Values follow a random walk that is pulled back
    toward the location's baseline, so readings change gradually (like real
    ice and weather) instead of jumping randomly every 10 seconds."""

    def __init__(self, device, drift, rng):
        self.location = device["location"]
        self.display_name = device.get("display_name", self.location)
        self.connection_env = device["connection_env"]
        self.baseline = device["baseline"]
        self.drift = drift
        self.rng = rng
        self.values = dict(self.baseline)  # Start at the baseline.

    def next_reading(self):
        """Move every measurement one step and return the JSON-ready reading."""
        for field in FIELDS:
            rule = self.drift[field]
            current = self.values[field]
            # Mean reversion: drift back toward the baseline by a fraction "pull",
            # plus a random step of up to +/- "step" units.
            current += rule["pull"] * (self.baseline[field] - current)
            current += self.rng.uniform(-rule["step"], rule["step"])
            # Keep values physically sensible (e.g. no negative snow).
            self.values[field] = min(rule["max"], max(rule["min"], current))

        reading = {"location": self.location, "timestamp": utc_timestamp()}
        reading.update({field: round(self.values[field], 1) for field in FIELDS})
        return reading


def local_status(reading):
    """Safety status of a single reading, using the project's rule.
    Only for the console log: the official status is computed by Stream
    Analytics on the 5-minute averages."""
    ice, surface = reading["iceThickness"], reading["surfaceTemperature"]
    if ice >= 30 and surface <= -2:
        return "Safe"
    if ice >= 25 and surface <= 0:
        return "Caution"
    return "Unsafe"


def connect_clients(sensors):
    """Create and connect one IoT Hub device client per sensor."""
    from azure.iot.device import IoTHubDeviceClient  # Not needed for --dry-run.

    missing = [s.connection_env for s in sensors if not os.environ.get(s.connection_env, "").strip()]
    if missing:
        sys.exit(
            "Missing device connection string(s): " + ", ".join(missing) +
            "\nCopy .env.example to .env and paste each device's primary connection string."
        )

    clients = {}
    for sensor in sensors:
        try:
            client = IoTHubDeviceClient.create_from_connection_string(
                os.environ[sensor.connection_env].strip()
            )
            client.connect()
        except Exception as error:
            sys.exit(
                f"Could not connect {sensor.location} ({type(error).__name__}). Check that "
                f"{sensor.connection_env} is the device's full primary connection string, "
                "the device is enabled in IoT Hub, and you are online."
            )
        clients[sensor.location] = client
        print(f"Connected: {sensor.display_name} ({sensor.location})")
    return clients


def send_reading(client, reading):
    """Send one reading as a JSON message. Content type and encoding tell
    IoT Hub (and anything reading from it) that the body is UTF-8 JSON."""
    from azure.iot.device import Message

    message = Message(json.dumps(reading))
    message.content_type = "application/json"
    message.content_encoding = "utf-8"
    client.send_message(message)


def run(args):
    load_dotenv()  # Reads .env in the current folder, if there is one.
    config = load_config(args.config)
    rng = random.Random(args.seed)
    sensors = [SimulatedSensor(d, config["drift"], rng) for d in config["devices"]]
    interval = args.interval if args.interval is not None else config.get("interval_seconds", 10)
    end_time = time.monotonic() + args.duration * 60 if args.duration else None

    clients = {} if args.dry_run else connect_clients(sensors)
    mode = "DRY RUN (nothing is sent)" if args.dry_run else "sending to IoT Hub"
    print(f"Simulating {len(sensors)} devices every {interval} s, {mode}. Press Ctrl+C to stop.")

    sent = failed = 0
    next_tick = time.monotonic()
    try:
        while end_time is None or time.monotonic() < end_time:
            for sensor in sensors:
                reading = sensor.next_reading()
                try:
                    if not args.dry_run:
                        send_reading(clients[sensor.location], reading)
                    sent += 1
                    print(f"{reading['timestamp']}  {sensor.display_name:<13} "
                          f"ice {reading['iceThickness']:>5.1f} cm  "
                          f"surface {reading['surfaceTemperature']:>5.1f} C  "
                          f"snow {reading['snowAccumulation']:>4.1f} cm  "
                          f"ext {reading['externalTemperature']:>5.1f} C  "
                          f"[{local_status(reading)}]")
                except Exception as error:  # Keep the other devices running.
                    failed += 1
                    print(f"Send failed for {sensor.location}: {type(error).__name__}: {error}",
                          file=sys.stderr)
            if args.count and sent + failed >= args.count:
                break
            # Schedule from a fixed start so the 10-second rhythm doesn't drift.
            next_tick += interval
            time.sleep(max(0, next_tick - time.monotonic()))
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        for client in clients.values():
            client.shutdown()
        print(f"Done. Messages sent: {sent}, failed: {failed}.")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Rideau Canal Skateway sensor simulator")
    parser.add_argument("--config", default=DEFAULT_CONFIG, help="path to sensor_config.json")
    parser.add_argument("--interval", type=float, help="seconds between readings (default 10)")
    parser.add_argument("--duration", type=float, help="stop after this many minutes")
    parser.add_argument("--count", type=int, help="stop after this many messages in total")
    parser.add_argument("--seed", type=int, help="random seed, for repeatable readings")
    parser.add_argument("--dry-run", action="store_true", help="print readings without sending")
    return parser.parse_args(argv)


if __name__ == "__main__":
    run(parse_args())
