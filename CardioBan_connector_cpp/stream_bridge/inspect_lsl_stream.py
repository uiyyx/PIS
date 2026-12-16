"""Inspect a live numeric LSL stream before connecting the GUI pipeline."""

from __future__ import annotations

import argparse
import sys
import time

from pylsl import StreamInlet, resolve_streams


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=20.0)
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--stream-type", default="Biosignal")
    parser.add_argument("--name")
    args = parser.parse_args()
    if args.seconds <= 0 or args.timeout <= 0:
        parser.error("--seconds and --timeout must be positive")

    streams = resolve_streams(wait_time=args.timeout)
    matches = [
        stream
        for stream in streams
        if stream.type() == args.stream_type
        and (args.name is None or stream.name() == args.name)
    ]
    if not matches:
        print(
            f"No LSL stream found with type {args.stream_type!r}. "
            "Discovered streams:",
            file=sys.stderr,
        )
        for stream in streams:
            print(
                f"  name={stream.name()!r}, type={stream.type()!r}",
                file=sys.stderr,
            )
        return 1
    if len(matches) > 1:
        print(
            "More than one matching stream; choose one with --name:",
            file=sys.stderr,
        )
        for stream in matches:
            print(f"  {stream.name()!r}", file=sys.stderr)
        return 2

    info = matches[0]
    print(
        f"Opening {info.name()!r}: type={info.type()!r}, "
        f"channels={info.channel_count()}, "
        f"nominal_rate={info.nominal_srate()} Hz, "
        f"format={info.channel_format()}"
    )
    inlet = StreamInlet(info)
    inlet.open_stream(timeout=args.timeout)
    sample_count = 0
    first_timestamp: float | None = None
    last_timestamp: float | None = None
    deadline = time.monotonic() + args.seconds
    try:
        while time.monotonic() < deadline:
            timeout = min(0.5, max(0.01, deadline - time.monotonic()))
            sample, timestamp = inlet.pull_sample(timeout=timeout)
            if sample is None:
                continue
            sample_count += 1
            if first_timestamp is None:
                first_timestamp = timestamp
            last_timestamp = timestamp
            if sample_count <= 5:
                print(f"sample {sample_count}: t={timestamp:.6f}, values={sample}")
    finally:
        inlet.close_stream()

    print(f"Received {sample_count} samples in {args.seconds:g} seconds.")
    if (
        sample_count > 1
        and first_timestamp is not None
        and last_timestamp is not None
        and last_timestamp > first_timestamp
    ):
        rate = (sample_count - 1) / (last_timestamp - first_timestamp)
        print(f"Observed rate: {rate:.2f} samples/second")
    if sample_count == 0:
        print("The stream resolved, but no samples arrived.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
