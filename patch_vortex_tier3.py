#!/usr/bin/env python3
"""
Vortex Tier 3 patches for onclite (waffle_kernel_xiaomi_onclite, Linux 4.9):
  1. Boeffla Wakelock Blocker (/sys/class/misc/boeffla_wakelock_blocker/wakelock_blocker)
  2. Adreno Idler (/sys/module/adreno_idler/parameters/*)
"""

from __future__ import annotations

import argparse
from pathlib import Path

WAKEUP_C = "drivers/base/power/wakeup.c"
ADRENO_TZ = "drivers/devfreq/governor_msm_adreno_tz.c"
ADRENO_IDLER = "drivers/devfreq/adreno_idler.c"
DEVFREQ_MK = "drivers/devfreq/Makefile"
DEVFREQ_KC = "drivers/devfreq/Kconfig"

BOEFFLA_BLOCK = r"""
/* Boeffla Wakelock Blocker */
#include <linux/miscdevice.h>
#include <linux/mutex.h>

#define BOEFFLA_WL_BUF_LEN 4096
static char boeffla_wl_list[BOEFFLA_WL_BUF_LEN] = "";
static DEFINE_MUTEX(boeffla_wl_lock);

static bool boeffla_wakelock_blocked(const char *name)
{
	char *p, *tok;
	size_t nlen;
	bool blocked = false;

	if (!name || !boeffla_wl_list[0])
		return false;

	nlen = strlen(name);
	p = boeffla_wl_list;
	while ((tok = strchr(p, ';')) != NULL) {
		if ((size_t)(tok - p) == nlen && !strncmp(p, name, nlen)) {
			blocked = true;
			break;
		}
		p = tok + 1;
	}
	if (!blocked && *p && !strcmp(p, name))
		blocked = true;

	return blocked;
}

static ssize_t boeffla_wl_show(struct device *dev,
			       struct device_attribute *attr, char *buf)
{
	ssize_t ret;

	mutex_lock(&boeffla_wl_lock);
	ret = scnprintf(buf, PAGE_SIZE, "%s\n", boeffla_wl_list);
	mutex_unlock(&boeffla_wl_lock);
	return ret;
}

static ssize_t boeffla_wl_store(struct device *dev,
				struct device_attribute *attr,
				const char *buf, size_t count)
{
	size_t len = min(count, (size_t)(BOEFFLA_WL_BUF_LEN - 1));

	mutex_lock(&boeffla_wl_lock);
	memcpy(boeffla_wl_list, buf, len);
	boeffla_wl_list[len] = '\0';
	while (len > 0 && (boeffla_wl_list[len - 1] == '\n' ||
			   boeffla_wl_list[len - 1] == '\r' ||
			   boeffla_wl_list[len - 1] == ' '))
		boeffla_wl_list[--len] = '\0';
	mutex_unlock(&boeffla_wl_lock);
	return count;
}

static DEVICE_ATTR(wakelock_blocker, 0644, boeffla_wl_show, boeffla_wl_store);

static struct miscdevice boeffla_wl_device = {
	.minor = MISC_DYNAMIC_MINOR,
	.name = "boeffla_wakelock_blocker",
};

static int __init boeffla_wl_init(void)
{
	int ret = misc_register(&boeffla_wl_device);

	if (ret)
		return ret;
	ret = device_create_file(boeffla_wl_device.this_device,
				 &dev_attr_wakelock_blocker);
	if (ret)
		misc_deregister(&boeffla_wl_device);
	return ret;
}
late_initcall(boeffla_wl_init);
/* End Boeffla Wakelock Blocker */
"""

ADRENO_IDLER_SRC = r"""/*
 * Author: Park Ju Hyung aka arter97 <qkrwngud825@gmail.com>
 * Adreno Idler - drops Adreno GPU frequency to idle faster.
 */

#include <linux/module.h>
#include <linux/devfreq.h>
#include <linux/msm_adreno_devfreq.h>

#define ADRENO_IDLER_MAJOR_VERSION 1
#define ADRENO_IDLER_MINOR_VERSION 1

static unsigned long idleworkload = 5000;
module_param_named(adreno_idler_idleworkload, idleworkload, ulong, 0664);

static unsigned int idlewait = 20;
module_param_named(adreno_idler_idlewait, idlewait, uint, 0664);

static unsigned int downdifferential = 20;
module_param_named(adreno_idler_downdifferential, downdifferential, uint, 0664);

static bool adreno_idler_active = true;
module_param_named(adreno_idler_active, adreno_idler_active, bool, 0664);

static unsigned int idlecount;

int adreno_idler(struct devfreq_dev_status stats, struct devfreq *devfreq,
		 unsigned long *freq)
{
	if (!adreno_idler_active)
		return 0;

	if (stats.busy_time < idleworkload) {
		idlecount++;
		if (*freq == devfreq->profile->freq_table[devfreq->profile->max_state - 1])
			return 1;
		if (idlecount >= idlewait &&
		    stats.busy_time * 100 < stats.total_time * downdifferential) {
			*freq = devfreq->profile->freq_table[devfreq->profile->max_state - 1];
			idlecount--;
			return 1;
		}
	} else {
		idlecount = 0;
	}

	return 0;
}
EXPORT_SYMBOL(adreno_idler);
"""


def patch_boeffla(root: Path) -> str:
    p = root / WAKEUP_C
    s = p.read_text(encoding="utf-8")
    if "boeffla_wakelock_blocker" in s:
        return "[tier3] Boeffla Wakelock Blocker already applied"

    anchor = "static void wakeup_source_activate(struct wakeup_source *ws)\n{"
    if anchor not in s:
        raise RuntimeError("wakeup_source_activate anchor not found")

    guard = (
        "static void wakeup_source_activate(struct wakeup_source *ws)\n{\n"
        "\tif (boeffla_wakelock_blocked(ws->name))\n"
        "\t\treturn;"
    )
    s = s.replace(anchor, BOEFFLA_BLOCK + "\n" + guard, 1)
    p.write_text(s, encoding="utf-8")
    return "[tier3] Applied Boeffla Wakelock Blocker to drivers/base/power/wakeup.c"


def patch_adreno_idler(root: Path) -> list[str]:
    msgs: list[str] = []
    idler_path = root / ADRENO_IDLER
    if not idler_path.exists():
        idler_path.write_text(ADRENO_IDLER_SRC, encoding="utf-8")
        msgs.append("[tier3] Created drivers/devfreq/adreno_idler.c")

    mk = root / DEVFREQ_MK
    mk_s = mk.read_text(encoding="utf-8")
    if "adreno_idler.o" not in mk_s:
        mk_s += "\nobj-$(CONFIG_ADRENO_IDLER) += adreno_idler.o\n"
        mk.write_text(mk_s, encoding="utf-8")
        msgs.append("[tier3] Added adreno_idler.o to drivers/devfreq/Makefile")

    kc = root / DEVFREQ_KC
    kc_s = kc.read_text(encoding="utf-8")
    if "config ADRENO_IDLER" not in kc_s:
        entry = (
            "\nconfig ADRENO_IDLER\n"
            "\tbool \"Adreno Idler\"\n"
            "\tdefault y\n"
            "\tdepends on DEVFREQ_GOV_MSM_ADRENO_TZ\n"
            "\thelp\n"
            "\t  Drops Adreno GPU frequency to idle faster.\n"
        )
        kc_s = kc_s.replace("\nendif # PM_DEVFREQ", entry + "\nendif # PM_DEVFREQ", 1)
        if "config ADRENO_IDLER" not in kc_s:
            kc_s += entry
        kc.write_text(kc_s, encoding="utf-8")
        msgs.append("[tier3] Added CONFIG_ADRENO_IDLER to drivers/devfreq/Kconfig")

    tz = root / ADRENO_TZ
    tz_s = tz.read_text(encoding="utf-8")
    if "adreno_idler(" not in tz_s:
        decl = (
            "#ifdef CONFIG_ADRENO_IDLER\n"
            "extern int adreno_idler(struct devfreq_dev_status stats, "
            "struct devfreq *devfreq, unsigned long *freq);\n"
            "#endif\n\n"
        )
        tz_anchor = "static int tz_get_target_freq("
        if tz_anchor not in tz_s:
            raise RuntimeError("tz_get_target_freq not found")
        tz_s = tz_s.replace(tz_anchor, decl + tz_anchor, 1)

        wl_anchor = "\tcompute_work_load(&stats, priv, devfreq);"
        if wl_anchor not in tz_s:
            raise RuntimeError("compute_work_load anchor not found")
        hook = (
            wl_anchor
            + "\n#ifdef CONFIG_ADRENO_IDLER\n"
            "\tif (adreno_idler(stats, devfreq, freq))\n"
            "\t\treturn 0;\n"
            "#endif"
        )
        tz_s = tz_s.replace(wl_anchor, hook, 1)
        tz.write_text(tz_s, encoding="utf-8")
        msgs.append("[tier3] Hooked adreno_idler into governor_msm_adreno_tz.c")

    return msgs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kernel", type=Path)
    args = ap.parse_args()

    print(patch_boeffla(args.kernel))
    for m in patch_adreno_idler(args.kernel):
        print(m)


if __name__ == "__main__":
    main()
