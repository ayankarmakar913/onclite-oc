#!/usr/bin/env python3
"""
Vortex Tier 2 DTS/EAS/devfreq tweaks for onclite (SDM632).

1. Fix 1996200 -> 1996800 typo in qcom,cpufreq-table-4 (sdm632.dtsi).
2. Extend mincpubw-cpufreq & cci-cpufreq cpu-to-dev-map-4 (sdm632.dtsi).
3. Extend EAS energy-costs (CPU_COST_1 / CLUSTER_COST_1) in sdm632-cpu.dtsi
   for 2150400 and 2208000 kHz on high/max profiles.
"""

from __future__ import annotations

import argparse
from pathlib import Path

DTS = "arch/arm64/boot/dts/qcom/sdm632.dtsi"
CPU_DTS = "arch/arm64/boot/dts/qcom/sdm632-cpu.dtsi"


def patch_sdm632_dtsi(path: Path, is_oc_2208: bool) -> list[str]:
    text = path.read_text(encoding="utf-8")
    changes: list[str] = []

    if "< 1996200 >" in text:
        text = text.replace("< 1996200 >", "< 1996800 >", 1)
        changes.append("sdm632.dtsi: fixed 1996200 -> 1996800 in cpufreq-table-4")

    if is_oc_2208:
        old_bw = "< 2016000 7104>;"
        new_bw = "< 2016000 7104>,\n\t\t\t\t< 2150400 7104>,\n\t\t\t\t< 2208000 7104>;"
        if old_bw in text and "< 2150400 7104>" not in text:
            text = text.replace(old_bw, new_bw, 1)
            changes.append("sdm632.dtsi: extended mincpubw cpu-to-dev-map-4 to 2208 MHz")

        old_cci = "< 1804800 787200>;      /* TURBO */"
        new_cci = (
            "< 1804800 787200>,      /* TURBO */\n"
            "\t\t\t\t< 2016000 787200>,\n"
            "\t\t\t\t< 2150400 787200>,\n"
            "\t\t\t\t< 2208000 787200>;"
        )
        if old_cci in text and "< 2016000 787200>" not in text:
            text = text.replace(old_cci, new_cci, 1)
            changes.append("sdm632.dtsi: extended cci cpu-to-dev-map-4 to 2208 MHz")

    path.write_text(text, encoding="utf-8")
    return changes


def patch_sdm632_cpu_dtsi(path: Path, is_oc_2208: bool) -> list[str]:
    if not is_oc_2208:
        return []

    text = path.read_text(encoding="utf-8")
    changes: list[str] = []

    old_cpu1 = "2016000\t6688"
    new_cpu1 = "2016000\t6688\n\t\t\t\t2150400\t7610\n\t\t\t\t2208000\t8025"
    if old_cpu1 in text and "2150400\t7610" not in text:
        text = text.replace(old_cpu1, new_cpu1, 1)
        changes.append("sdm632-cpu.dtsi: extended CPU_COST_1 to 2150.4 / 2208.0 MHz")

    old_cl1 = "2016000\t377"
    new_cl1 = "2016000\t377\n\t\t\t\t2150400\t429\n\t\t\t\t2208000\t452"
    if old_cl1 in text and "2150400\t429" not in text:
        text = text.replace(old_cl1, new_cl1, 1)
        changes.append("sdm632-cpu.dtsi: extended CLUSTER_COST_1 to 2150.4 / 2208.0 MHz")

    path.write_text(text, encoding="utf-8")
    return changes


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kernel", type=Path)
    ap.add_argument("--level", required=True)
    args = ap.parse_args()

    is_oc_2208 = args.level in {"high", "max", "extreme", "extreme-v"}
    changes = []
    changes += patch_sdm632_dtsi(args.kernel / DTS, is_oc_2208)
    changes += patch_sdm632_cpu_dtsi(args.kernel / CPU_DTS, is_oc_2208)

    if changes:
        for c in changes:
            print(f"[tier2] {c}")
    else:
        print(f"[tier2] no changes for level={args.level}")


if __name__ == "__main__":
    main()
