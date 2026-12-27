#!/usr/bin/env python3
"""
No-op guard for Vortex SDM632 builds:
CPU overclock is intentionally disabled on all profiles (both Cluster 0 and
Cluster 1 are hard-clamped below Linux at 1804.8 MHz / L = 0x5e).
"""

from __future__ import annotations

import argparse
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kernel", type=Path)
    ap.add_argument("--level", required=True)
    args = ap.parse_args()
    print(f"[tier2] profile={args.level}: CPU OC disabled (both clusters capped at 1804.8 MHz; CPR4 untouched)")


if __name__ == "__main__":
    main()
