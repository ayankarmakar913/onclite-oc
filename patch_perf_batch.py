#!/usr/bin/env python3
"""
Performance Optimization Batch for Hyperion (lineage-23.2 / lineage-24.0, Linux 4.9):
  1. msm_adreno_tz ramp/idle tuning (pairs cleanly with Adreno Idler)
  2. Backlight Dimmer (/sys/module/mdss_dsi_panel/parameters/backlight_dimmer)
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

ADRENO_TZ = "drivers/devfreq/governor_msm_adreno_tz.c"
MDSS_BL_C = "drivers/video/fbdev/msm/mdss_dsi_panel.c"


def patch_adreno_tz_tuning(root: Path) -> list[str]:
    msgs: list[str] = []
    p = root / ADRENO_TZ
    s = p.read_text(encoding="utf-8")
    changed = False

    repls = [
        (r"(#define\s+FLOOR\s+)5000\b", r"\g<1>3000", "FLOOR 5000 -> 3000"),
        (r"(#define\s+MIN_BUSY\s+)1000\b", r"\g<1>500", "MIN_BUSY 1000 -> 500"),
        (r"(#define\s+CEILING\s+)50000\b", r"\g<1>40000", "CEILING 50000 -> 40000"),
    ]
    for pat, rep, desc in repls:
        ns, n = re.subn(pat, rep, s, count=1)
        if n:
            s = ns
            changed = True
            msgs.append(f"[perf] {ADRENO_TZ}: {desc}")

    if changed:
        p.write_text(s, encoding="utf-8")
    else:
        msgs.append(f"[perf] {ADRENO_TZ}: already tuned or anchors not matched")
    return msgs


def patch_backlight_dimmer(root: Path) -> list[str]:
    msgs: list[str] = []
    p = root / MDSS_BL_C
    s = p.read_text(encoding="utf-8")
    if "backlight_dimmer" in s:
        return [f"[perf] {MDSS_BL_C}: backlight_dimmer already present"]

    params = (
        "\n/* Backlight Dimmer */\n"
        "static bool backlight_dimmer;\n"
        "module_param_named(backlight_dimmer, backlight_dimmer, bool, 0664);\n"
        "static unsigned int backlight_min = 10;\n"
        "module_param_named(backlight_min, backlight_min, uint, 0664);\n\n"
    )
    fn_anchor = "static void mdss_dsi_panel_bl_ctrl(struct mdss_panel_data *pdata,\n\t\t\t\t\t\t\tu32 bl_level)\n{"
    if fn_anchor not in s:
        raise RuntimeError("mdss_dsi_panel_bl_ctrl anchor not found in mdss_dsi_panel.c")

    s = s.replace(fn_anchor, params + fn_anchor, 1)

    guard_anchor = "\tstatic u32 old_bl_level = 0;\n"
    dim_logic = (
        "\tstatic u32 old_bl_level = 0;\n"
        "\n"
        "\tif (backlight_dimmer && bl_level > 0 && bl_level < backlight_min)\n"
        "\t\tbl_level = (bl_level * backlight_min) / (backlight_min + 10);\n"
    )
    if guard_anchor not in s:
        raise RuntimeError("old_bl_level anchor not found in mdss_dsi_panel.c")
    s = s.replace(guard_anchor, dim_logic, 1)

    p.write_text(s, encoding="utf-8")
    msgs.append(f"[perf] {MDSS_BL_C}: added backlight_dimmer (default off)")
    return msgs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kernel", type=Path)
    args = ap.parse_args()

    for m in patch_adreno_tz_tuning(args.kernel):
        print(m)
    for m in patch_backlight_dimmer(args.kernel):
        print(m)


if __name__ == "__main__":
    main()
