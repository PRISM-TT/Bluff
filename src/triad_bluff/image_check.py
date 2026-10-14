"""Validate a submitted immutable image using the actual SDK Docker lifecycle."""

import argparse

from .engine import GameConfig
from .event import preflight
from .resources import ResourceLimits, ResourcePool
from .submissions import inspect_image


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("image", help="locally available repository@sha256:digest")
    parser.add_argument(
        "--approved-base", action="append", default=[],
        help="organizer-approved dependency base digest; repeat for multiple bases",
    )
    parser.add_argument("--players", type=int, default=4)
    parser.add_argument("--decks", type=int, default=1)
    parser.add_argument("--cpu-limit", type=float, default=1)
    parser.add_argument("--ram-limit", type=int, default=1024**3)
    parser.add_argument("--gpu-device", help="exclusive host GPU/MIG identifier")
    parser.add_argument(
        "--gpu-memory",
        type=int,
        default=0,
        help="verified assigned device capacity in bytes",
    )
    args = parser.parse_args()
    if bool(args.gpu_device) != bool(args.gpu_memory):
        parser.error("--gpu-device and --gpu-memory must be supplied together")
    policy = ResourceLimits(
        cpu=args.cpu_limit, ram_bytes=args.ram_limit,
        gpu_bytes=min(args.gpu_memory, 1024**3)
    )
    image = inspect_image(args.image, policy, approved_bases=args.approved_base)
    pool = ResourcePool(
        policy.cpu,
        policy.ram_bytes,
        policy.scratch_bytes,
        {args.gpu_device: args.gpu_memory} if args.gpu_device else {},
    )
    preflight(image, GameConfig(players=args.players, decks=args.decks), pool)
    print("Image metadata and initialize/place/challenge/done lifecycle passed")


if __name__ == "__main__":
    main()
