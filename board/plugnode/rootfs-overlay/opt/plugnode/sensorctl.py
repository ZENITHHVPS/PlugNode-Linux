#!/usr/bin/env python3
"""sensorctl - operator tool for the PlugNode sensor service (member 2).

    sensorctl supported            what this image can manage
    sensorctl validate             check /etc/plugnode/sensors.json
    sensorctl status [--json]      live view from /run/plugnode/status.json
    sensorctl read dht11-1         one-off read, straight from the driver
    sensorctl watch                follow the event socket as a consumer

``validate`` and ``read`` are the two commands used during bring-up: they
answer "is my wiring/configuration right" without starting or restarting the
service.  ``watch`` is also how member 4 can inspect the event stream.
"""

import argparse
import json
import os
import socket
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from plugnode import __version__                       # noqa: E402
from plugnode.config import Config                     # noqa: E402
from plugnode.drivers import create_driver             # noqa: E402
from plugnode.errors import PlugNodeError              # noqa: E402
from plugnode.registry import (describe_supported,     # noqa: E402
                               load_registry)
from plugnode.status import read_status                # noqa: E402


def cmd_supported(_args):
    print("supported sensor types:")
    print(describe_supported())
    return 0


def cmd_validate(args, config):
    registry = load_registry(config.registry_path)
    print("registry: %s" % config.registry_path)
    for spec in registry.sensors:
        print("  %-12s type=%-6s gpio=%-3s backend=%-6s interval=%.2fs %s"
              % (spec["id"], spec["type"], spec["gpio"], spec["backend"],
                 spec["poll_interval_s"],
                 "enabled" if spec["enabled"] else "disabled"))
    for warning in registry.warnings:
        print("warning: %s" % warning)
    print("valid: %d sensor(s), %d enabled"
          % (len(registry.sensors), len(registry.enabled)))
    return 0


def cmd_status(args, config):
    path = config.status_path
    if not os.path.exists(path):
        sys.stderr.write("sensorctl: no status file at %s - is sensord "
                         "running?\n" % path)
        return 1
    data = read_status(path)
    if args.json:
        print(json.dumps(data, indent=2, sort_keys=True))
        return 0
    print("device %s   pid %s   uptime %ss   sink %s"
          % (data["device_id"], data["pid"], data["uptime_s"],
             data.get("sink", {}).get("kind", "?")))
    print("%-12s %-6s %-4s %-9s %-8s %-6s %-6s %s"
          % ("SENSOR", "TYPE", "GPIO", "STATE", "BACKEND", "OK", "FAIL",
             "LAST"))
    for entry in data["sensors"]:
        last = entry.get("last_value")
        if isinstance(entry.get("last_values"), dict):
            last = ",".join("%s=%s" % (k, v)
                            for k, v in sorted(entry["last_values"].items()))
        print("%-12s %-6s %-4s %-9s %-8s %-6s %-6s %s"
              % (entry["id"], entry["type"], entry["gpio"], entry["state"],
                 str(entry.get("backend"))[:8], entry.get("reads_ok"),
                 entry.get("reads_failed"), "" if last is None else last))
        if entry.get("last_error"):
            print("%-12s last error: %s" % ("", entry["last_error"]))
    return 0


def cmd_read(args, config):
    registry = load_registry(config.registry_path)
    spec = registry.by_id(args.sensor)
    if spec is None:
        sys.stderr.write("sensorctl: no sensor %r in the registry\n"
                         % args.sensor)
        return 2
    driver = create_driver(spec, logger=None, state_dir=config.state_dir)
    driver.probe()
    try:
        readings = driver.read()
    finally:
        driver.close()
    print("sensor %s (type=%s gpio=%s backend=%s)"
          % (spec["id"], spec["type"], spec["gpio"], driver.backend_used))
    for item in readings:
        print("  %-12s %8s %s %s" % (item["metric"], item["value"],
                                     item.get("unit", ""),
                                     item.get("extra") or ""))
    return 0


def cmd_watch(args, config):
    path = args.socket or config.get("sink", "socket_path")
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        client.connect(path)
    except OSError as exc:
        sys.stderr.write("sensorctl: cannot connect to %s: %s\n"
                         % (path, exc))
        return 1
    print("# watching %s (ctrl-c to stop)" % path)
    sys.stdout.flush()
    buffer = b""
    try:
        while True:
            chunk = client.recv(4096)
            if not chunk:
                print("# service closed the connection")
                return 0
            buffer += chunk
            while b"\n" in buffer:
                line, buffer = buffer.split(b"\n", 1)
                if line.strip():
                    print(line.decode())
                    sys.stdout.flush()
    except KeyboardInterrupt:
        return 0
    finally:
        client.close()


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    parser = argparse.ArgumentParser(
        prog="sensorctl",
        description="PlugNode sensor service control tool")
    parser.add_argument("--config", default=None)
    parser.add_argument("--version", action="version",
                        version="sensorctl %s" % __version__)
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser("supported", help="list supported sensor types")
    subparsers.add_parser("validate", help="validate the sensor registry")

    status = subparsers.add_parser("status", help="show the live status")
    status.add_argument("--json", action="store_true")

    read = subparsers.add_parser("read", help="read one sensor once")
    read.add_argument("sensor")

    watch = subparsers.add_parser("watch", help="stream events from the socket")
    watch.add_argument("--socket", default=None)

    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0

    try:
        config = Config.load(args.config)
    except PlugNodeError as exc:
        sys.stderr.write("sensorctl: %s\n" % exc)
        return 2

    handlers = {
        "supported": lambda: cmd_supported(args),
        "validate": lambda: cmd_validate(args, config),
        "status": lambda: cmd_status(args, config),
        "read": lambda: cmd_read(args, config),
        "watch": lambda: cmd_watch(args, config),
    }
    try:
        return handlers[args.command]()
    except PlugNodeError as exc:
        sys.stderr.write("sensorctl: %s\n" % exc)
        return 2
    except KeyboardInterrupt:                        # pragma: no cover
        return 0


if __name__ == "__main__":
    sys.exit(main())
