#!/usr/bin/env python3
"""
Vortex Kernel (Xiaomi Redmi 7 / Y3, SDM632 / onclite) GPU-only overclock patcher.

CPU (ALL 4 profiles — NO CPU overclock):
  Both Cluster 0 (apcs_c0_pll) and Cluster 1 (apcs_c1_pll) are capped at
  1804.8 MHz (1804800 kHz, L = 0x5e). On SDM632 hardware, both CPU clusters are
  hard-clamped below Linux at 1804.8 MHz, so higher entries waste voltage/heat
  for 0% extra performance. CPR4 voltage corners in sdm632-regulator.dtsi are
  left completely untouched.

GPU (Adreno 506, stock = 725 MHz, GPLL3 VCO = 1.0–2.0 GHz untouched,
divide-by-2 via gfx3d_clk_src, all OC steps mapped to corner 7):
  safe  : 800 MHz (gpll3 = 1600000000) — +10.3% over stock, recommended safe daily OC
  high  : 825 MHz (gpll3 = 1650000000) — +13.8% over stock, recommended max daily OC
  max   : 840 MHz (gpll3 = 1680000000) — +15.9% over stock, thermal/silicon-lottery sensitive
  ultra : 850 MHz (gpll3 = 1700000000) — +17.2% over stock, experimental / golden-chip only
          (silent pixel corruption started at 854–855 MHz on test unit at corner 7 voltage)

Note: The GPU LDO override in sdm632-regulator.dtsi is inactive when the
LDO-mode fuse is disabled (BHS mode uses pm8953_s2_level), so
sdm632-regulator.dtsi is intentionally left untouched.

Files touched:
  drivers/clk/msm/clock-cpu-sdm632.c   (cap apcs_c0_pll & apcs_c1_pll at 1804.8 MHz)
  drivers/clk/msm/clock-gcc-8953.c     (append profile steps to ftbl_gfx3d_clk_src_sdm632)
  arch/arm64/boot/dts/qcom/sdm632.dtsi (cap CPU tables at 1804.8 MHz; extend gfxfreq-corner & gpu-pwrlevels)
  drivers/gpu/msm/kgsl_pwrctrl.h       (raise KGSL_MAX_PWRLEVELS 10 -> 16)
  include/linux/msm_adreno_devfreq.h   (raise MSM_ADRENO_MAX_PWRLEVELS 10 -> 16)
  anykernel.sh                         (set exact per-profile kernel.string)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

DTS = "arch/arm64/boot/dts/qcom/sdm632.dtsi"
CLK_GCC = "drivers/clk/msm/clock-gcc-8953.c"
CLK_CPU = "drivers/clk/msm/clock-cpu-sdm632.c"
KGSL_HDR = "drivers/gpu/msm/kgsl_pwrctrl.h"
DEVFREQ_HDR = "include/linux/msm_adreno_devfreq.h"
ANYKERNEL = "anykernel.sh"
STATE = ".oc-state.json"

CPU_CAP_HZ = 1804800000
CPU_CAP_KHZ = 1804800

PROFILES = {
    "safe": {
        "gpu_mhz": 800,
        "steps": [
            (800000000, 1600000000),
        ],
        "label": "CPU 1.8 GHz | GPU 800 MHz | Safe Daily OC",
    },
    "high": {
        "gpu_mhz": 825,
        "steps": [
            (800000000, 1600000000),
            (825000000, 1650000000),
        ],
        "label": "CPU 1.8 GHz | GPU 825 MHz | Max Daily OC",
    },
    "max": {
        "gpu_mhz": 840,
        "steps": [
            (800000000, 1600000000),
            (825000000, 1650000000),
            (840000000, 1680000000),
        ],
        "label": "CPU 1.8 GHz | GPU 840 MHz | Thermal/Silicon-Lottery",
    },
    "ultra": {
        "gpu_mhz": 850,
        "steps": [
            (800000000, 1600000000),
            (825000000, 1650000000),
            (840000000, 1680000000),
            (850000000, 1700000000),
        ],
        "label": "CPU 1.8 GHz | GPU 850 MHz | Experimental / Golden-Chip",
    },
}


class PatchError(RuntimeError):
    pass


def fail(msg: str) -> None:
    raise PatchError(msg)


def read(root: Path, rel: str) -> str:
    p = root / rel
    if not p.is_file():
        fail(f"missing file: {rel}")
    return p.read_text(encoding="utf-8")


def write(root: Path, rel: str, text: str) -> None:
    (root / rel).write_text(text, encoding="utf-8")


def cap_cpu_clock_driver(root: Path) -> None:
    s = read(root, CLK_CPU)
    # Cap both apcs_c0_pll and apcs_c1_pll .max_rate and VDD_MX_FMAX_MAP2 at 1804.8 MHz
    s_new, n1 = re.subn(
        r"(\.max_rate\s*=\s*)2016000000UL",
        r"\g<1>1804800000UL",
        s,
    )
    s_new, n2 = re.subn(
        r"(VDD_MX_FMAX_MAP2\(\s*MIN\s*,\s*1200000000UL\s*,\s*LOWER\s*,\s*)2016000000UL(\s*\))",
        r"\g<1>1804800000UL\g<2>",
        s_new,
    )
    if n1 == 0 and "1804800000UL" not in s:
        fail(f"could not find .max_rate = 2016000000UL in {CLK_CPU}")
    if n2 == 0 and "VDD_MX_FMAX_MAP2(MIN, 1200000000UL, LOWER, 1804800000UL)" not in s_new:
        fail(f"could not find VDD_MX_FMAX_MAP2 ceiling in {CLK_CPU}")
    write(root, CLK_CPU, s_new)
    print(f"[oc] {CLK_CPU}: capped apcs_c0_pll & apcs_c1_pll at 1804.8 MHz (max_rate={n1}, fmax={n2})")


def cap_cpu_dts_tables(dts: str) -> str:
    # Remove any entry > 1804800000 from qcom,speed{0,2,6}-bin-v0-c{0,1}
    for tbl in (
        "qcom,speed0-bin-v0-c0",
        "qcom,speed0-bin-v0-c1",
        "qcom,speed2-bin-v0-c0",
        "qcom,speed2-bin-v0-c1",
        "qcom,speed6-bin-v0-c0",
        "qcom,speed6-bin-v0-c1",
    ):
        pat = re.compile(rf"({re.escape(tbl)}\s*=\s*)(.*?)(;)", re.DOTALL)
        m = pat.search(dts)
        if not m:
            continue
        body = m.group(2)
        rows = re.findall(r"<\s*(\d+)\s+(\d+)\s*>", body)
        kept = [(int(f), int(c)) for f, c in rows if int(f) <= CPU_CAP_HZ]
        if len(kept) != len(rows):
            formatted = "\n" + ",\n".join(f"\t\t< {f:10d} {c}>" for f, c in kept)
            dts = dts[: m.start()] + m.group(1) + formatted + m.group(3) + dts[m.end() :]
            print(f"[oc] {DTS}: capped {tbl} at {CPU_CAP_HZ} Hz ({len(rows)} -> {len(kept)} entries)")

    # Remove any entry > 1804800 from qcom,cpufreq-table-0 and qcom,cpufreq-table-4
    for tbl in ("qcom,cpufreq-table-0", "qcom,cpufreq-table-4"):
        pat = re.compile(rf"({re.escape(tbl)}\s*=\s*)(.*?)(;)", re.DOTALL)
        m = pat.search(dts)
        if not m:
            continue
        body = m.group(2)
        freqs = [int(x) for x in re.findall(r"<\s*(\d+)\s*>", body)]
        kept = [f for f in freqs if f <= CPU_CAP_KHZ]
        if len(kept) != len(freqs):
            formatted = "\n" + ",\n".join(f"\t\t\t< {f:7d} >" for f in kept)
            dts = dts[: m.start()] + m.group(1) + formatted + m.group(3) + dts[m.end() :]
            print(f"[oc] {DTS}: capped {tbl} at {CPU_CAP_KHZ} kHz ({len(freqs)} -> {len(kept)} entries)")

    return dts


def patch_gpu_clock_table(root: Path, steps: list[tuple[int, int]]) -> None:
    s = read(root, CLK_GCC)
    pat = re.compile(
        r"(static\s+struct\s+clk_freq_tbl\s+ftbl_gfx3d_clk_src_sdm632\[\]\s*=\s*\{)(.*?)(F_END\s*\};)",
        re.DOTALL,
    )
    m = pat.search(s)
    if not m:
        fail(f"ftbl_gfx3d_clk_src_sdm632 not found in {CLK_GCC}")

    body = m.group(2)
    # Remove any previously added OC rows (> 725 MHz) so re-runs stay clean
    body = re.sub(
        r"^[ \t]*F_MM\(\s*(?:800|825|840|850)000000\b.*?\n",
        "",
        body,
        flags=re.MULTILINE,
    )
    # Append ONLY the exact profile steps (no freq > target exposed)
    extra = "".join(
        f"\tF_MM( {freq:9d},    {gpll3:10d},               gpll3,    1,    0,     0),\n"
        for freq, gpll3 in steps
    )
    body = body.rstrip() + "\n" + extra + "\n\t"
    s_new = s[: m.start()] + m.group(1) + body + m.group(3) + s[m.end() :]

    # Safety check: verify GPLL3 VCO cap (2000000000) is untouched
    if "VDD_DIG_FMAX_MAP1(SVS, 2000000000)" not in s_new:
        fail(f"GPLL3 VCO cap unexpectedly altered in {CLK_GCC}")

    write(root, CLK_GCC, s_new)
    print(f"[oc] {CLK_GCC}: ftbl_gfx3d_clk_src_sdm632 updated with {[f // 1000000 for f, _ in steps]} MHz")


def patch_gpu_dts(dts: str, steps: list[tuple[int, int]]) -> str:
    # 1. qcom,gfxfreq-corner: strip any > 725 MHz entries, then append exact profile steps at corner 7
    cpat = re.compile(r"(qcom,gfxfreq-corner\s*=\s*)(.*?)(;)", re.DOTALL)
    cm = cpat.search(dts)
    if not cm:
        fail(f"qcom,gfxfreq-corner not found in {DTS}")
    rows = [(int(f), int(c)) for f, c in re.findall(r"<\s*(\d+)\s+(\d+)\s*>", cm.group(2))]
    base_rows = [(f, c) for f, c in rows if f <= 725000000]
    all_rows = base_rows + [(freq, 7) for freq, _ in steps]
    c_body = "\n" + ",\n".join(f"\t\t < {f:9d}   {c} >" for f, c in all_rows)
    dts = dts[: cm.start()] + cm.group(1) + c_body + cm.group(3) + dts[cm.end() :]
    print(f"[oc] {DTS}: qcom,gfxfreq-corner mapped {[f // 1000000 for f, _ in steps]} MHz -> corner 7")

    # 2. qcom,gpu-pwrlevels: keep all lower stock steps (<= 725 MHz) intact, prepend OC steps (highest at reg=0)
    ppat = re.compile(
        r"(qcom,gpu-pwrlevels\s*\{\s*#address-cells\s*=\s*<1>;\s*#size-cells\s*=\s*<0>;\s*compatible\s*=\s*\"qcom,gpu-pwrlevels\";)(.*?)(\n\t\};)",
        re.DOTALL,
    )
    pm = ppat.search(dts)
    if not pm:
        fail(f"qcom,gpu-pwrlevels not found in {DTS}")

    node_pat = re.compile(r"qcom,gpu-pwrlevel@\d+\s*\{(.*?)\n\t\t\};", re.DOTALL)
    stock_levels = []
    for nm in node_pat.finditer(pm.group(2)):
        nb = nm.group(1)
        fq_m = re.search(r"qcom,gpu-freq\s*=\s*<(\d+)>", nb)
        bf_m = re.search(r"qcom,bus-freq\s*=\s*<(\d+)>", nb)
        bn_m = re.search(r"qcom,bus-min\s*=\s*<(\d+)>", nb)
        bx_m = re.search(r"qcom,bus-max\s*=\s*<(\d+)>", nb)
        if not (fq_m and bf_m and bn_m and bx_m):
            continue
        fq = int(fq_m.group(1))
        if fq <= 725000000:
            stock_levels.append((fq, int(bf_m.group(1)), int(bn_m.group(1)), int(bx_m.group(1))))

    if not stock_levels or stock_levels[0][0] != 725000000:
        fail(f"unexpected stock qcom,gpu-pwrlevels top entry: {stock_levels[:2]}")

    oc_levels = [(freq, 10, 10, 10) for freq, _ in reversed(steps)]
    combined = oc_levels + stock_levels

    blocks = []
    for idx, (fq, bf, bn, bx) in enumerate(combined):
        blocks.append(
            f"\n\t\tqcom,gpu-pwrlevel@{idx} {{\n"
            f"\t\t\treg = <{idx}>;\n"
            f"\t\t\tqcom,gpu-freq = <{fq}>;\n"
            f"\t\t\tqcom,bus-freq = <{bf}>;\n"
            f"\t\t\tqcom,bus-min = <{bn}>;\n"
            f"\t\t\tqcom,bus-max = <{bx}>;\n"
            f"\t\t}};"
        )
    dts = dts[: pm.start()] + pm.group(1) + "\n" + "\n".join(blocks) + pm.group(3) + dts[pm.end() :]

    # Keep ca-target-pwrlevel (400 MHz) and initial-pwrlevel (320 MHz) aligned with prepended OC steps
    shift = len(oc_levels)
    dts, n_ca = re.subn(r"(qcom,ca-target-pwrlevel\s*=\s*<)\d+(>;)", rf"\g<1>{4 + shift}\g<2>", dts, count=1)
    dts, n_in = re.subn(r"(qcom,initial-pwrlevel\s*=\s*<)\d+(>;)", rf"\g<1>{5 + shift}\g<2>", dts, count=1)
    if n_ca != 1 or n_in != 1:
        fail("could not shift qcom,ca-target-pwrlevel / qcom,initial-pwrlevel")

    print(
        f"[oc] {DTS}: qcom,gpu-pwrlevels now has {len(combined)} levels "
        f"(top={combined[0][0] // 1000000} MHz, ca-target=<{4 + shift}>, initial=<{5 + shift}>)"
    )
    return dts


def bump_max_pwrlevels(root: Path, new_max: int = 16) -> None:
    for rel, macro in (
        (KGSL_HDR, "KGSL_MAX_PWRLEVELS"),
        (DEVFREQ_HDR, "MSM_ADRENO_MAX_PWRLEVELS"),
    ):
        s = read(root, rel)
        s_new, n = re.subn(rf"(#define\s+{macro}\s+)\d+\b", rf"\g<1>{new_max}", s, count=1)
        if n != 1:
            fail(f"could not find {macro} in {rel}")
        write(root, rel, s_new)
        print(f"[oc] {rel}: {macro} -> {new_max}")


def update_anykernel_string(root: Path, label: str) -> None:
    ak = root / ANYKERNEL
    if not ak.is_file():
        return
    s = ak.read_text(encoding="utf-8")
    new_line = f"kernel.string=Vortex Kernel by ayankarmakar913 ({label})"
    s_new, n = re.subn(r"^kernel\.string=.*$", new_line, s, count=1, flags=re.MULTILINE)
    if n == 1:
        ak.write_text(s_new, encoding="utf-8")
        print(f"[oc] {ANYKERNEL}: {new_line}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kernel", type=Path)
    ap.add_argument("--level", choices=sorted(PROFILES.keys()), required=True)
    args = ap.parse_args()

    root = args.kernel.resolve()
    prof = PROFILES[args.level]

    cap_cpu_clock_driver(root)
    dts = read(root, DTS)
    dts = cap_cpu_dts_tables(dts)
    dts = patch_gpu_dts(dts, prof["steps"])
    write(root, DTS, dts)

    patch_gpu_clock_table(root, prof["steps"])
    bump_max_pwrlevels(root, 16)
    update_anykernel_string(root, prof["label"])

    (root / STATE).write_text(
        json.dumps(
            {
                "profile": args.level,
                "cpu_max_khz": CPU_CAP_KHZ,
                "gpu_max_mhz": prof["gpu_mhz"],
                "gpu_steps": prof["steps"],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"[oc] Applied profile '{args.level}' (CPU max 1804.8 MHz | GPU max {prof['gpu_mhz']} MHz)")


if __name__ == "__main__":
    try:
        main()
    except PatchError as exc:
        print(f"[oc] ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
