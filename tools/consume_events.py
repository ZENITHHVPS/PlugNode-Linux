#!/usr/bin/env python3
"""consume_events.py - reference client for the sensord event socket.

The sensor service publishes newline-delimited JSON on a UNIX domain socket
(default /run/plugnode/events.sock).  This script is the minimal consumer and
doubles as the starting point for member 4's MQTT bridge and member 3's queue
writer: connect, read lines, hand each event to a callback.

    ./consume_events.py                       pretty print
    ./consume_events.py --raw                 print the JSON lines verbatim
    ./consume_events.py --stats               counts per metric every 5s
    ./consume_events.py --socket /tmp/x.sock  alternative socket
"""

import argparse
import collections
import json
import os
import socket
import sys
import time

DEFAULT_SOCKET = "/run/plugnode/events.sock"


def connect(path, retry_s=10.0):
    deadline = time.time() + retry_s
    while True:
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            client.connect(path)
            return client
        except OSError as exc:
            client.close()
            if time.time() >= deadline:
                raise SystemExit("cannot connect to %s: %s" % (path, exc))
            time.sleep(0.3)


def main(argv=None):
    parser = argparse.ArgumentParser(description="read the PlugNode event socket")
    parser.add_argument("--socket", default=os.environ.get("PLUGNODE_SOCKET",
                                                           DEFAULT_SOCKET))
    parser.add_argument("--raw", action="store_true")
    parser.add_argument("--stats", action="store_true")
    parser.add_argument("--once", action="store_true", help="exit after one event")
    args = parser.parse_args(argv)

    client = connect(args.socket)
    print("# connected to %s" % args.socket, file=sys.stderr)
    counters = collections.Counter()
    next_report = time.time() + 5.0
    buffer = b""
    try:
        while True:
            chunk = client.recv(8192)
            if not chunk:
                print("# service closed the connection", file=sys.stderr)
                return 0
            buffer += chunk
            while b"\n" in buffer:
                line, buffer = buffer.split(b"\n", 1)
                if not line.strip():
                    continue
                event = json.loads(line.decode())
                counters[(event.get("sensor_id", "-"),
                          event.get("metric", event.get("event")))] += 1
                if args.raw:
                    print(line.decode())
                elif not args.stats:
                    if event.get("event") in ("reading", "motion"):
                        print("%s %-10s %-12s %8s %-4s %s"
                              % (event["ts"][11:23], event["sensor_id"],
                                 event["metric"], event["value"],
                                 event.get("unit", ""),
                                 event.get("edge", "")))
                    else:
                        print("%s %-10s %-12s %s"
                              % (event["ts"][11:23],
                                 event.get("sensor_id", "service"),
                                 event["event"],
                                 event.get("state") or
                                 event.get("code") or ""))
                sys.stdout.flush()
                if args.once:
                    return 0
            if args.stats and time.time() >= next_report:
                next_report = time.time() + 5.0
                print("# %s  %s" % (time.strftime("%H:%M:%S"),
                                    dict(counters)))
    except KeyboardInterrupt:
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
