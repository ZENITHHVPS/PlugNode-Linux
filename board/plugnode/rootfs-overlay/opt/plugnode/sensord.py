#!/usr/bin/env python3
"""sensord - PlugNode Linux sensor-management daemon (member 2).

Runs in the foreground; /etc/init.d/S51sensord starts it under a respawn
supervisor.  Kept as a thin entry point so the logic stays importable and
testable in plugnode/service.py.

    sensord.py                          run with /etc/plugnode/sensord.conf
    sensord.py --check                  validate configuration and exit
    sensord.py --foreground             log to the console as well
    sensord.py --config /tmp/test.conf  alternative configuration
"""

import argparse
import os
import sys

# Allow running this file directly from the overlay directory (no install,
# no PYTHONPATH): the package sits next to this script.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from plugnode import __version__                      # noqa: E402
from plugnode.config import Config                    # noqa: E402
from plugnode.errors import PlugNodeError             # noqa: E402
from plugnode.logging_setup import setup_logging      # noqa: E402
from plugnode.registry import load_registry           # noqa: E402
from plugnode.service import SensorService            # noqa: E402


def parse_args(argv):
    parser = argparse.ArgumentParser(description="PlugNode sensor service")
    parser.add_argument("--config", default=None,
                        help="configuration file (default %s)"
                             % "/etc/plugnode/sensord.conf")
    parser.add_argument("--registry", default=None,
                        help="override the sensor registry path")
    parser.add_argument("--foreground", action="store_true",
                        help="also log to the console")
    parser.add_argument("--check", action="store_true",
                        help="validate configuration/registry and exit")
    parser.add_argument("--show-config", action="store_true",
                        help="print the effective configuration and exit")
    parser.add_argument("--log-level", default=None,
                        help="debug|info|warning|error (default from config)")
    parser.add_argument("--version", action="version",
                        version="sensord %s (PlugNode Linux, member 2)"
                                % __version__)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv if argv is not None else sys.argv[1:])

    try:
        config = Config.load(args.config)
    except PlugNodeError as exc:
        sys.stderr.write("sensord: configuration error: %s\n" % exc)
        return 2

    if args.registry:
        config.values[("sensord", "registry")] = args.registry
    if args.log_level:
        config.values[("sensord", "log_level")] = args.log_level

    log = setup_logging(config.log_level, config.get("sensord", "log_file"),
                        console=args.foreground)

    if args.show_config:
        for (section, key) in sorted(config.values):
            print("%s.%s = %s" % (section, key, config.get(section, key)))
        return 0

    try:
        registry = load_registry(config.registry_path)
    except PlugNodeError as exc:
        log.error("sensor registry invalid: %s", exc)
        sys.stderr.write("sensord: sensor registry invalid: %s\n" % exc)
        return 2

    if args.check:
        print("configuration : %s" % (config.path or "<defaults>"))
        print("device id     : %s" % config.device_id)
        print("registry      : %s" % config.registry_path)
        print("state dir     : %s" % config.state_dir)
        print("sink          : %s" % config.get("sink", "kind"))
        print("sensors       :")
        for spec in registry.sensors:
            print("  %-12s type=%-6s gpio=%-3s backend=%-6s every %.2fs %s"
                  % (spec["id"], spec["type"], spec["gpio"], spec["backend"],
                     spec["poll_interval_s"],
                     "" if spec["enabled"] else "(disabled)"))
        for warning in registry.warnings:
            print("warning       : %s" % warning)
        return 0

    try:
        service = SensorService(config, log)
    except PlugNodeError as exc:
        log.error("cannot start: %s", exc)
        sys.stderr.write("sensord: cannot start: %s\n" % exc)
        return 2

    try:
        return service.run()
    except KeyboardInterrupt:                     # pragma: no cover
        return service.shutdown()


if __name__ == "__main__":
    sys.exit(main())
