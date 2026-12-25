#!/usr/bin/env python3
"""
Vortex Tier 2 + 4-profile DTS/EAS/devfreq/PLL tweaks for onclite (SDM632).

Profiles:
  safe  (base=safe): c0 1.8048 GHz (stock), c1 2.016 GHz, GPU 725 MHz (stock V)
  high  (base=high): c0 1.8048 GHz (stock), c1 2.208 GHz, GPU 800 MHz (1.065 V big / stock little)
  max   (base=max):  c0 2.016 GHz,          c1 2.208 GHz, GPU 825 MHz (1.10 V big / stock little / 800 mV GPU)
  ultra (base=max):  c0 2.208 GHz,          c1 2.208 GHz, GPU 825 MHz (1.10 V both CPU / 800 mV GPU)
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

DTS = "arch/arm64/boot/dts/qcom/sdm632.dtsi"
CPU_DTS = "arch/arm64/boot/dts/qcom/sdm632-cpu.dtsi"
REG_DTS = "arch/arm64/boot/dts/qcom/sdm632-regulator.dtsi"
CLK_SDM632 = "drivers/clk/msm/clock-cpu-sdm632.c"


def prop_pattern(name: str) -> re.Pattern:
    return re.compile(rf"({re.escape(name)}\s*=\s*)((?:<[^>]*>\s*,?\s*)+);", re.S)


def add_pairs(text: str, name: str, pairs: list[tuple[int, int]]) -> tuple[str, bool]:
    m = prop_pattern(name).search(text)
    if not m:
        raise RuntimeError(f"property not found: {name}")
    body = m.group(2)
    found = {(int(a), int(b)) for a, b in re.findall(r"<\s*(\d+)\s+(\d+)\s*>", body)}
    added = [p for p in pairs if p not in found]
    if not added:
        return text, False
    body_new = body.rstrip()
    if not body_new.endswith(","):
        body_new += ","
    body_new += " " + ", ".join(f"<{a} {b}>" for a, b in added)
    return text[: m.start(2)] + body_new + text[m.end(2) :], True


def add_values(text: str, name: str, values: list[int]) -> tuple[str, bool]:
    m = prop_pattern(name).search(text)
    if not m:
        raise RuntimeError(f"property not found: {name}")
    body = m.group(2)
    found = {int(v) for v in re.findall(r"<\s*(\d+)\s*>", body)}
    added = [v for v in values if v not in found]
    if not added:
        return text, False
    body_new = body.rstrip()
    if not body_new.endswith(","):
        body_new += ","
    body_new += " " + ", ".join(f"<{v}>" for v in added)
    return text[: m.start(2)] + body_new + text[m.end(2) :], True


def append_array(text: str, name: str, values: list[int]) -> str:
    m = prop_pattern(name).search(text)
    if not m:
        raise RuntimeError(f"property not found: {name}")
    body = m.group(2)
    inner = re.search(r"<([^>]*)>", body, re.S)
    if not inner:
        raise RuntimeError(f"malformed array: {name}")
    new = inner.group(1).rstrip() + " " + " ".join(str(v) for v in values)
    body_new = body[: inner.start(1)] + new + body[inner.end(1) :]
    return text[: m.start(2)] + body_new + text[m.end(2) :]


def node_block(text: str, label: str) -> tuple[int, int]:
    start = text.find(label)
    if start < 0:
        raise RuntimeError(f"node not found: {label}")
    brace = text.find("{", start)
    depth = 0
    for i in range(brace, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return start, i + 1
    raise RuntimeError(f"unbalanced braces in {label}")


def lift_pll(src: str, symbol: str) -> tuple[str, int]:
    pos = src.find(f"static struct pll_clk {symbol}")
    if pos < 0:
        raise RuntimeError(f"PLL not found: {symbol}")
    end = src.find("};", pos)
    if end < 0:
        raise RuntimeError(f"PLL end not found: {symbol}")
    blk = src[pos:end]
    n = blk.count("2016000000UL")
    if n == 0:
        return src, 0
    blk = blk.replace("2016000000UL", "2208000000UL")
    return src[:pos] + blk + src[end:], n


def patch_clock_sdm632(path: Path, c1_2208: bool, c0_2208: bool) -> list[str]:
    if not c1_2208 and not c0_2208:
        return []
    text = path.read_text(encoding="utf-8")
    changes: list[str] = []

    if c1_2208:
        text, n1 = lift_pll(text, "apcs_c1_pll")
        if n1:
            changes.append(f"clock-cpu-sdm632.c: apcs_c1_pll 2016->2208 MHz ({n1} sites)")
    if c0_2208:
        text, n0 = lift_pll(text, "apcs_c0_pll")
        if n0:
            changes.append(f"clock-cpu-sdm632.c: apcs_c0_pll 2016->2208 MHz ({n0} sites)")

    path.write_text(text, encoding="utf-8")
    return changes


def patch_sdm632_dtsi(path: Path, c1_2208: bool, c0_mode: str) -> list[str]:
    text = path.read_text(encoding="utf-8")
    changes: list[str] = []

    if "< 1996200 >" in text:
        text = text.replace("< 1996200 >", "< 1996800 >", 1)
        changes.append("sdm632.dtsi: fixed 1996200 -> 1996800 in cpufreq-table-4")

    if c1_2208:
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

    if c0_mode == "2016":
        c0_pairs = [(2016000000, 8)]
        c0_khz = [2016000]
        bw0_extra = "< 1804800 5859>,\n\t\t\t\t< 2016000 5859>;"
        cci0_extra = (
            "< 1670400 787200>,      /* TURBO */\n"
            "\t\t\t\t< 1804800 787200>,\n"
            "\t\t\t\t< 2016000 787200>;"
        )
    elif c0_mode == "2208":
        c0_pairs = [(2150400000, 8), (2208000000, 9)]
        c0_khz = [2150400, 2208000]
        bw0_extra = (
            "< 1804800 5859>,\n"
            "\t\t\t\t< 2150400 5859>,\n"
            "\t\t\t\t< 2208000 5859>;"
        )
        cci0_extra = (
            "< 1670400 787200>,      /* TURBO */\n"
            "\t\t\t\t< 1804800 787200>,\n"
            "\t\t\t\t< 2150400 787200>,\n"
            "\t\t\t\t< 2208000 787200>;"
        )
    else:
        c0_pairs = []
        c0_khz = []
        bw0_extra = ""
        cci0_extra = ""

    if c0_pairs:
        for prop in ("qcom,speed0-bin-v0-c0", "qcom,speed2-bin-v0-c0", "qcom,speed6-bin-v0-c0"):
            text, changed = add_pairs(text, prop, c0_pairs)
            if changed:
                changes.append(f"sdm632.dtsi: {prop} += {c0_pairs}")
        text, changed = add_values(text, "qcom,cpufreq-table-0", c0_khz)
        if changed:
            changes.append(f"sdm632.dtsi: qcom,cpufreq-table-0 += {c0_khz}")

        old_bw0 = "< 1804800 5859>;"
        if old_bw0 in text and bw0_extra:
            text = text.replace(old_bw0, bw0_extra, 1)
            changes.append(f"sdm632.dtsi: extended mincpubw cpu-to-dev-map-0 to {c0_mode} MHz")

        old_cci0 = "< 1670400 787200>;      /* TURBO */"
        if old_cci0 in text and cci0_extra:
            text = text.replace(old_cci0, cci0_extra, 1)
            changes.append(f"sdm632.dtsi: extended cci cpu-to-dev-map-0 to {c0_mode} MHz")

    path.write_text(text, encoding="utf-8")
    return changes


def patch_apc0_cpr(path: Path, c0_mode: str) -> list[str]:
    if c0_mode == "stock":
        return []
    text = path.read_text(encoding="utf-8")
    start, end = node_block(text, "apc0_pwrcl_vreg")
    blk = text[start:end]

    if c0_mode == "2016":
        new_max = "8"
        fmax_map = "1 3 4 8"
        ceilings = [1065000]  # stock little ceiling
        floors = [500000]
        ranges = [50000]
        mem_acc = [3]
        freqs = [2016000000]
        desc = "7 -> 8 corners (2016 MHz @ 1065 mV stock ceiling)"
    elif c0_mode == "2208":
        new_max = "9"
        fmax_map = "1 3 4 9"
        ceilings = [1100000, 1100000]
        floors = [500000, 500000]
        ranges = [50000, 50000]
        mem_acc = [3, 3]
        freqs = [2150400000, 2208000000]
        desc = "7 -> 9 corners (2150.4/2208 MHz @ 1100 mV ceiling)"
    else:
        return []

    blk = re.sub(r"(regulator-max-microvolt\s*=\s*<)7(>;)", rf"\g<1>{new_max}\g<2>", blk, count=1)
    blk = re.sub(r"(qcom,cpr-corners\s*=\s*<)7(>;)", rf"\g<1>{new_max}\g<2>", blk, count=1)
    blk = re.sub(r"(qcom,cpr-corner-fmax-map\s*=\s*<)[^>]*(>;)", rf"\g<1>{fmax_map}\g<2>", blk, count=1)
    for name, vals in (
        ("qcom,cpr-voltage-ceiling", ceilings),
        ("qcom,cpr-voltage-floor", floors),
        ("qcom,cpr-floor-to-ceiling-max-range", ranges),
        ("qcom,mem-acc-voltage", mem_acc),
        ("qcom,corner-frequencies", freqs),
    ):
        blk = append_array(blk, name, vals)

    path.write_text(text[:start] + blk + text[end:], encoding="utf-8")
    return [f"sdm632-regulator.dtsi: apc0_pwrcl_vreg {desc}"]


def patch_sdm632_cpu_dtsi(path: Path, c1_2208: bool, c0_mode: str) -> list[str]:
    if not c1_2208 and c0_mode == "stock":
        return []
    text = path.read_text(encoding="utf-8")
    changes: list[str] = []

    if c1_2208:
        if "2016000\t6688" in text and "2150400\t7610" not in text:
            text = text.replace(
                "2016000\t6688",
                "2016000\t6688\n\t\t\t\t2150400\t7610\n\t\t\t\t2208000\t8025",
                1,
            )
            changes.append("sdm632-cpu.dtsi: extended CPU_COST_1 to 2150.4 / 2208.0 MHz")

        if "2016000\t377" in text and "2150400\t429" not in text:
            text = text.replace(
                "2016000\t377",
                "2016000\t377\n\t\t\t\t2150400\t429\n\t\t\t\t2208000\t452",
                1,
            )
            changes.append("sdm632-cpu.dtsi: extended CLUSTER_COST_1 to 2150.4 / 2208.0 MHz")

    if c0_mode == "2016":
        if "1804800\t194" in text and "2016000\t256" not in text:
            text = text.replace(
                "1804800\t194",
                "1804800\t194\n\t\t\t\t2016000\t256",
                1,
            )
            changes.append("sdm632-cpu.dtsi: extended CPU_COST_0 to 2016.0 MHz")
        if "1804800\t54" in text and "2016000\t70" not in text:
            text = text.replace(
                "1804800\t54",
                "1804800\t54\n\t\t\t\t2016000\t70",
                1,
            )
            changes.append("sdm632-cpu.dtsi: extended CLUSTER_COST_0 to 2016.0 MHz")
    elif c0_mode == "2208":
        if "1804800\t194" in text and "2150400\t292" not in text:
            text = text.replace(
                "1804800\t194",
                "1804800\t194\n\t\t\t\t2150400\t292\n\t\t\t\t2208000\t308",
                1,
            )
            changes.append("sdm632-cpu.dtsi: extended CPU_COST_0 to 2150.4 / 2208.0 MHz")
        if "1804800\t54" in text and "2150400\t79" not in text:
            text = text.replace(
                "1804800\t54",
                "1804800\t54\n\t\t\t\t2150400\t79\n\t\t\t\t2208000\t83",
                1,
            )
            changes.append("sdm632-cpu.dtsi: extended CLUSTER_COST_0 to 2150.4 / 2208.0 MHz")

    path.write_text(text, encoding="utf-8")
    return changes


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kernel", type=Path)
    ap.add_argument("--level", required=True)
    args = ap.parse_args()

    lvl = args.level
    if lvl == "safe":
        c1_2208, c0_mode = False, "stock"
    elif lvl == "high":
        c1_2208, c0_mode = True, "stock"
    elif lvl == "max":
        c1_2208, c0_mode = True, "2016"
    elif lvl == "ultra":
        c1_2208, c0_mode = True, "2208"
    else:
        raise ValueError(f"unknown profile: {lvl}")

    c0_2208 = c0_mode == "2208"

    changes: list[str] = []
    changes += patch_clock_sdm632(args.kernel / CLK_SDM632, c1_2208, c0_2208)
    changes += patch_sdm632_dtsi(args.kernel / DTS, c1_2208, c0_mode)
    changes += patch_apc0_cpr(args.kernel / REG_DTS, c0_mode)
    changes += patch_sdm632_cpu_dtsi(args.kernel / CPU_DTS, c1_2208, c0_mode)

    for c in changes:
        print(f"[tier2] {c}")
    if not changes:
        print(f"[tier2] no changes for level={lvl}")


if __name__ == "__main__":
    main()
