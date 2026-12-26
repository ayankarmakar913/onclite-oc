#!/usr/bin/env python3
"""
Vortex Tier 3 patches for onclite (waffle_kernel_xiaomi_onclite, Linux 4.9):
  1. Boeffla Wakelock Blocker (/sys/class/misc/boeffla_wakelock_blocker/wakelock_blocker)
  2. Adreno Idler (/sys/module/adreno_idler/parameters/*)
  3. KCAL display color control (/sys/devices/platform/kcal_ctrl.0/*)
  4. Sound Control (/sys/kernel/sound_control/*) for sdm660_cdc msm-digital-cdc-legacy.c
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

WAKEUP_C = "drivers/base/power/wakeup.c"
ADRENO_TZ = "drivers/devfreq/governor_msm_adreno_tz.c"
ADRENO_IDLER = "drivers/devfreq/adreno_idler.c"
DEVFREQ_MK = "drivers/devfreq/Makefile"
DEVFREQ_KC = "drivers/devfreq/Kconfig"

MDSS_PP_C = "drivers/video/fbdev/msm/mdss_mdp_pp.c"
MDSS_KCAL_C = "drivers/video/fbdev/msm/mdss_kcal_ctrl.c"
MDSS_MK = "drivers/video/fbdev/msm/Makefile"
MDSS_KC = "drivers/video/fbdev/msm/Kconfig"

AUDIO_CDC_C = "techpack/audio/asoc/codecs/sdm660_cdc/msm-digital-cdc-legacy.c"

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
	if (!adreno_idler_active || !devfreq || !devfreq->profile ||
	    !devfreq->profile->freq_table || !devfreq->profile->max_state)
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

MDSS_PP_KCAL_HOOK = r"""
/* KCAL display color control hook */
#ifdef CONFIG_KCAL_CTRL
static struct mdp_pcc_data_v1_7 kcal_pcc_payload;
static struct mdp_pa_data_v1_7 kcal_pa_payload;

int mdss_mdp_pp_kcal_update(int enable, int red, int green, int blue,
			    int invert, int sat, int val, int cont, int hue)
{
	struct mdp_pcc_cfg_data *pcc_cfg;
	struct mdp_pa_v2_cfg_data *pa_cfg;
	u32 rr, gg, bb, cc;

	if (!mdss_pp_res)
		return -ENODEV;

	mutex_lock(&mdss_pp_mutex);

	pcc_cfg = &mdss_pp_res->pcc_disp_cfg[0];
	pa_cfg = &mdss_pp_res->pa_v2_disp_cfg[0];

	if (!enable) {
		pcc_cfg->ops = MDP_PP_OPS_DISABLE;
		pa_cfg->flags = MDP_PP_OPS_DISABLE;
		mdss_pp_res->pp_disp_flags[0] |=
			PP_FLAGS_DIRTY_PCC | PP_FLAGS_DIRTY_PA;
		mutex_unlock(&mdss_pp_mutex);
		return 0;
	}

	if (invert) {
		rr = ((u32)(-(red << 7))) & 0x3FFFF;
		gg = ((u32)(-(green << 7))) & 0x3FFFF;
		bb = ((u32)(-(blue << 7))) & 0x3FFFF;
		cc = 0x7FFF;
	} else {
		rr = ((u32)(red << 7)) & 0x3FFFF;
		gg = ((u32)(green << 7)) & 0x3FFFF;
		bb = ((u32)(blue << 7)) & 0x3FFFF;
		cc = 0;
	}

	memset(pcc_cfg, 0, sizeof(*pcc_cfg));
	pcc_cfg->block = MDP_LOGICAL_BLOCK_DISP_0;
	pcc_cfg->ops = MDP_PP_OPS_ENABLE | MDP_PP_OPS_WRITE;

	if (pp_ops[PCC].pp_set_config) {
		memset(&kcal_pcc_payload, 0, sizeof(kcal_pcc_payload));
		kcal_pcc_payload.r.r = rr;
		kcal_pcc_payload.r.c = cc;
		kcal_pcc_payload.g.g = gg;
		kcal_pcc_payload.g.c = cc;
		kcal_pcc_payload.b.b = bb;
		kcal_pcc_payload.b.c = cc;
		pcc_cfg->version = mdp_pcc_v1_7;
		pcc_cfg->cfg_payload = &kcal_pcc_payload;
	} else {
		pcc_cfg->r.r = rr;
		pcc_cfg->r.c = cc;
		pcc_cfg->g.g = gg;
		pcc_cfg->g.c = cc;
		pcc_cfg->b.b = bb;
		pcc_cfg->b.c = cc;
	}

	if (pp_ops[PA].pp_set_config) {
		memset(pa_cfg, 0, sizeof(*pa_cfg));
		memset(&kcal_pa_payload, 0, sizeof(kcal_pa_payload));
		pa_cfg->version = mdp_pa_v1_7;
		pa_cfg->block = MDP_LOGICAL_BLOCK_DISP_0;
		pa_cfg->flags = MDP_PP_OPS_ENABLE | MDP_PP_OPS_WRITE |
				MDP_PP_PA_HUE_ENABLE | MDP_PP_PA_SAT_ENABLE |
				MDP_PP_PA_VAL_ENABLE | MDP_PP_PA_CONT_ENABLE;
		kcal_pa_payload.mode = MDP_PP_PA_HUE_MASK |
				       MDP_PP_PA_SAT_MASK |
				       MDP_PP_PA_VAL_MASK |
				       MDP_PP_PA_CONT_MASK;
		if (sat == 128)
			kcal_pa_payload.mode |= MDP_PP_PA_SAT_ZERO_EXP_EN;
		kcal_pa_payload.global_hue_adj = (u32)(hue & 0xFFF);
		kcal_pa_payload.global_sat_adj =
			(u32)((sat == 128 ? 0 : sat - 255) & 0xFFFF);
		kcal_pa_payload.global_val_adj =
			(u32)((val - 255) & 0xFF);
		kcal_pa_payload.global_cont_adj =
			(u32)((cont - 255) & 0xFF);
		pa_cfg->cfg_payload = &kcal_pa_payload;
		mdss_pp_res->pp_disp_flags[0] |= PP_FLAGS_DIRTY_PA;
	}

	mdss_pp_res->pp_disp_flags[0] |= PP_FLAGS_DIRTY_PCC;
	mutex_unlock(&mdss_pp_mutex);
	return 0;
}
EXPORT_SYMBOL(mdss_mdp_pp_kcal_update);
#endif /* CONFIG_KCAL_CTRL */
/* End KCAL hook */
"""

MDSS_KCAL_SRC = r"""/*
 * KCAL display color control sysfs driver for Qualcomm MDSS (onclite / SDM632)
 * Exposes standard /sys/devices/platform/kcal_ctrl.0/* interface.
 */

#include <linux/kernel.h>
#include <linux/module.h>
#include <linux/platform_device.h>
#include <linux/init.h>

extern int mdss_mdp_pp_kcal_update(int enable, int red, int green, int blue,
				   int invert, int sat, int val, int cont,
				   int hue);

struct kcal_lut_data {
	int red;
	int green;
	int blue;
	int minimum;
	int enable;
	int invert;
	int sat;
	int hue;
	int val;
	int cont;
};

static struct kcal_lut_data kcal_data = {
	.red = 256,
	.green = 256,
	.blue = 256,
	.minimum = 35,
	.enable = 0,
	.invert = 0,
	.sat = 255,
	.hue = 0,
	.val = 255,
	.cont = 255,
};

static void kcal_apply(void)
{
	mdss_mdp_pp_kcal_update(kcal_data.enable,
				kcal_data.red, kcal_data.green, kcal_data.blue,
				kcal_data.invert, kcal_data.sat, kcal_data.val,
				kcal_data.cont, kcal_data.hue);
}

static ssize_t kcal_store(struct device *dev, struct device_attribute *attr,
			  const char *buf, size_t count)
{
	int r, g, b;

	if (sscanf(buf, "%d %d %d", &r, &g, &b) != 3)
		return -EINVAL;

	if (r < 0 || r > 256 || g < 0 || g > 256 || b < 0 || b > 256)
		return -EINVAL;

	kcal_data.red = max(r, kcal_data.minimum);
	kcal_data.green = max(g, kcal_data.minimum);
	kcal_data.blue = max(b, kcal_data.minimum);
	kcal_apply();
	return count;
}

static ssize_t kcal_show(struct device *dev, struct device_attribute *attr,
			 char *buf)
{
	return scnprintf(buf, PAGE_SIZE, "%d %d %d\n",
			 kcal_data.red, kcal_data.green, kcal_data.blue);
}

static ssize_t kcal_min_store(struct device *dev, struct device_attribute *attr,
			      const char *buf, size_t count)
{
	int v;

	if (kstrtoint(buf, 10, &v) || v < 0 || v > 256)
		return -EINVAL;
	kcal_data.minimum = v;
	kcal_apply();
	return count;
}

static ssize_t kcal_min_show(struct device *dev, struct device_attribute *attr,
			     char *buf)
{
	return scnprintf(buf, PAGE_SIZE, "%d\n", kcal_data.minimum);
}

static ssize_t kcal_enable_store(struct device *dev,
				 struct device_attribute *attr,
				 const char *buf, size_t count)
{
	int v;

	if (kstrtoint(buf, 10, &v) || (v != 0 && v != 1))
		return -EINVAL;
	kcal_data.enable = v;
	kcal_apply();
	return count;
}

static ssize_t kcal_enable_show(struct device *dev,
				struct device_attribute *attr, char *buf)
{
	return scnprintf(buf, PAGE_SIZE, "%d\n", kcal_data.enable);
}

static ssize_t kcal_invert_store(struct device *dev,
				 struct device_attribute *attr,
				 const char *buf, size_t count)
{
	int v;

	if (kstrtoint(buf, 10, &v) || (v != 0 && v != 1))
		return -EINVAL;
	kcal_data.invert = v;
	kcal_apply();
	return count;
}

static ssize_t kcal_invert_show(struct device *dev,
				struct device_attribute *attr, char *buf)
{
	return scnprintf(buf, PAGE_SIZE, "%d\n", kcal_data.invert);
}

static ssize_t kcal_sat_store(struct device *dev, struct device_attribute *attr,
			      const char *buf, size_t count)
{
	int v;

	if (kstrtoint(buf, 10, &v) || (v != 128 && (v < 224 || v > 383)))
		return -EINVAL;
	kcal_data.sat = v;
	kcal_apply();
	return count;
}

static ssize_t kcal_sat_show(struct device *dev, struct device_attribute *attr,
			     char *buf)
{
	return scnprintf(buf, PAGE_SIZE, "%d\n", kcal_data.sat);
}

static ssize_t kcal_hue_store(struct device *dev, struct device_attribute *attr,
			      const char *buf, size_t count)
{
	int v;

	if (kstrtoint(buf, 10, &v) || v < 0 || v > 1536)
		return -EINVAL;
	kcal_data.hue = v;
	kcal_apply();
	return count;
}

static ssize_t kcal_hue_show(struct device *dev, struct device_attribute *attr,
			     char *buf)
{
	return scnprintf(buf, PAGE_SIZE, "%d\n", kcal_data.hue);
}

static ssize_t kcal_val_store(struct device *dev, struct device_attribute *attr,
			      const char *buf, size_t count)
{
	int v;

	if (kstrtoint(buf, 10, &v) || v < 128 || v > 383)
		return -EINVAL;
	kcal_data.val = v;
	kcal_apply();
	return count;
}

static ssize_t kcal_val_show(struct device *dev, struct device_attribute *attr,
			     char *buf)
{
	return scnprintf(buf, PAGE_SIZE, "%d\n", kcal_data.val);
}

static ssize_t kcal_cont_store(struct device *dev,
			       struct device_attribute *attr,
			       const char *buf, size_t count)
{
	int v;

	if (kstrtoint(buf, 10, &v) || v < 128 || v > 383)
		return -EINVAL;
	kcal_data.cont = v;
	kcal_apply();
	return count;
}

static ssize_t kcal_cont_show(struct device *dev, struct device_attribute *attr,
			      char *buf)
{
	return scnprintf(buf, PAGE_SIZE, "%d\n", kcal_data.cont);
}

static DEVICE_ATTR(kcal, 0644, kcal_show, kcal_store);
static DEVICE_ATTR(kcal_min, 0644, kcal_min_show, kcal_min_store);
static DEVICE_ATTR(kcal_enable, 0644, kcal_enable_show, kcal_enable_store);
static DEVICE_ATTR(kcal_invert, 0644, kcal_invert_show, kcal_invert_store);
static DEVICE_ATTR(kcal_sat, 0644, kcal_sat_show, kcal_sat_store);
static DEVICE_ATTR(kcal_hue, 0644, kcal_hue_show, kcal_hue_store);
static DEVICE_ATTR(kcal_val, 0644, kcal_val_show, kcal_val_store);
static DEVICE_ATTR(kcal_cont, 0644, kcal_cont_show, kcal_cont_store);

static int kcal_ctrl_probe(struct platform_device *pdev)
{
	int ret = 0;

	ret |= device_create_file(&pdev->dev, &dev_attr_kcal);
	ret |= device_create_file(&pdev->dev, &dev_attr_kcal_min);
	ret |= device_create_file(&pdev->dev, &dev_attr_kcal_enable);
	ret |= device_create_file(&pdev->dev, &dev_attr_kcal_invert);
	ret |= device_create_file(&pdev->dev, &dev_attr_kcal_sat);
	ret |= device_create_file(&pdev->dev, &dev_attr_kcal_hue);
	ret |= device_create_file(&pdev->dev, &dev_attr_kcal_val);
	ret |= device_create_file(&pdev->dev, &dev_attr_kcal_cont);
	if (ret)
		pr_err("kcal_ctrl: failed creating sysfs files\n");
	else
		pr_info("kcal_ctrl: initialized\n");
	return ret;
}

static int kcal_ctrl_remove(struct platform_device *pdev)
{
	device_remove_file(&pdev->dev, &dev_attr_kcal);
	device_remove_file(&pdev->dev, &dev_attr_kcal_min);
	device_remove_file(&pdev->dev, &dev_attr_kcal_enable);
	device_remove_file(&pdev->dev, &dev_attr_kcal_invert);
	device_remove_file(&pdev->dev, &dev_attr_kcal_sat);
	device_remove_file(&pdev->dev, &dev_attr_kcal_hue);
	device_remove_file(&pdev->dev, &dev_attr_kcal_val);
	device_remove_file(&pdev->dev, &dev_attr_kcal_cont);
	return 0;
}

static struct platform_driver kcal_ctrl_driver = {
	.probe = kcal_ctrl_probe,
	.remove = kcal_ctrl_remove,
	.driver = {
		.name = "kcal_ctrl",
		.owner = THIS_MODULE,
	},
};

static struct platform_device kcal_ctrl_device = {
	.name = "kcal_ctrl",
	.id = 0,
};

static int __init kcal_ctrl_init(void)
{
	int ret = platform_driver_register(&kcal_ctrl_driver);

	if (ret)
		return ret;
	ret = platform_device_register(&kcal_ctrl_device);
	if (ret)
		platform_driver_unregister(&kcal_ctrl_driver);
	return ret;
}
late_initcall(kcal_ctrl_init);
"""

SOUND_CONTROL_BLOCK = r"""
/* Sound Control (/sys/kernel/sound_control/) */
static struct snd_soc_codec *sc_codec;
static int sc_hp_l;
static int sc_hp_r;
static int sc_spk;
static int sc_ear;
static int sc_mic;
static int sc_cam_mic;

static int sc_clamp_s8(int val)
{
	if (val < -84)
		return -84;
	if (val > 40)
		return 40;
	return val;
}

static void sc_apply_gain(unsigned int reg, int gain)
{
	if (!sc_codec)
		return;
	snd_soc_write(sc_codec, reg, (u8)sc_clamp_s8(gain));
}

static ssize_t sc_hp_show(struct kobject *kobj, struct kobj_attribute *attr,
			  char *buf)
{
	return scnprintf(buf, PAGE_SIZE, "%d %d\n", sc_hp_l, sc_hp_r);
}

static ssize_t sc_hp_store(struct kobject *kobj, struct kobj_attribute *attr,
			   const char *buf, size_t count)
{
	int l, r;

	if (sscanf(buf, "%d %d", &l, &r) == 2) {
		sc_hp_l = clamp(l, -40, 20);
		sc_hp_r = clamp(r, -40, 20);
	} else if (kstrtoint(buf, 10, &l) == 0) {
		sc_hp_l = sc_hp_r = clamp(l, -40, 20);
	} else {
		return -EINVAL;
	}
	sc_apply_gain(MSM89XX_CDC_CORE_RX1_VOL_CTL_B2_CTL, sc_hp_l);
	sc_apply_gain(MSM89XX_CDC_CORE_RX2_VOL_CTL_B2_CTL, sc_hp_r);
	return count;
}

static ssize_t sc_spk_show(struct kobject *kobj, struct kobj_attribute *attr,
			   char *buf)
{
	return scnprintf(buf, PAGE_SIZE, "%d\n", sc_spk);
}

static ssize_t sc_spk_store(struct kobject *kobj, struct kobj_attribute *attr,
			    const char *buf, size_t count)
{
	int v;

	if (kstrtoint(buf, 10, &v))
		return -EINVAL;
	sc_spk = clamp(v, -40, 20);
	sc_apply_gain(MSM89XX_CDC_CORE_RX3_VOL_CTL_B2_CTL, sc_spk);
	return count;
}

static ssize_t sc_ear_show(struct kobject *kobj, struct kobj_attribute *attr,
			   char *buf)
{
	return scnprintf(buf, PAGE_SIZE, "%d\n", sc_ear);
}

static ssize_t sc_ear_store(struct kobject *kobj, struct kobj_attribute *attr,
			    const char *buf, size_t count)
{
	int v;

	if (kstrtoint(buf, 10, &v))
		return -EINVAL;
	sc_ear = clamp(v, -40, 20);
	sc_apply_gain(MSM89XX_CDC_CORE_RX1_VOL_CTL_B2_CTL, sc_ear);
	return count;
}

static ssize_t sc_mic_show(struct kobject *kobj, struct kobj_attribute *attr,
			   char *buf)
{
	return scnprintf(buf, PAGE_SIZE, "%d\n", sc_mic);
}

static ssize_t sc_mic_store(struct kobject *kobj, struct kobj_attribute *attr,
			    const char *buf, size_t count)
{
	int v;

	if (kstrtoint(buf, 10, &v))
		return -EINVAL;
	sc_mic = clamp(v, -40, 20);
	sc_apply_gain(MSM89XX_CDC_CORE_TX1_VOL_CTL_GAIN, sc_mic);
	return count;
}

static ssize_t sc_cam_mic_show(struct kobject *kobj,
			       struct kobj_attribute *attr, char *buf)
{
	return scnprintf(buf, PAGE_SIZE, "%d\n", sc_cam_mic);
}

static ssize_t sc_cam_mic_store(struct kobject *kobj,
				struct kobj_attribute *attr,
				const char *buf, size_t count)
{
	int v;

	if (kstrtoint(buf, 10, &v))
		return -EINVAL;
	sc_cam_mic = clamp(v, -40, 20);
	sc_apply_gain(MSM89XX_CDC_CORE_TX2_VOL_CTL_GAIN, sc_cam_mic);
	sc_apply_gain(MSM89XX_CDC_CORE_TX3_VOL_CTL_GAIN, sc_cam_mic);
	return count;
}

static struct kobj_attribute sc_hp_attr =
	__ATTR(headphone_gain, 0644, sc_hp_show, sc_hp_store);
static struct kobj_attribute sc_spk_attr =
	__ATTR(speaker_gain, 0644, sc_spk_show, sc_spk_store);
static struct kobj_attribute sc_ear_attr =
	__ATTR(earpiece_gain, 0644, sc_ear_show, sc_ear_store);
static struct kobj_attribute sc_mic_attr =
	__ATTR(mic_gain, 0644, sc_mic_show, sc_mic_store);
static struct kobj_attribute sc_cam_mic_attr =
	__ATTR(cam_mic_gain, 0644, sc_cam_mic_show, sc_cam_mic_store);

static struct attribute *sc_attrs[] = {
	&sc_hp_attr.attr,
	&sc_spk_attr.attr,
	&sc_ear_attr.attr,
	&sc_mic_attr.attr,
	&sc_cam_mic_attr.attr,
	NULL,
};

static struct attribute_group sc_attr_group = {
	.attrs = sc_attrs,
};

static struct kobject *sc_kobj;

static void sc_init_sysfs(void)
{
	if (sc_kobj)
		return;
	sc_kobj = kobject_create_and_add("sound_control", kernel_kobj);
	if (!sc_kobj)
		return;
	if (sysfs_create_group(sc_kobj, &sc_attr_group))
		pr_err("sound_control: failed to create sysfs group\n");
	else
		pr_info("sound_control: initialized\n");
}
/* End Sound Control */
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
            "\tdepends on DEVFREQ_GOV_QCOM_ADRENO_TZ\n"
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


def patch_kcal(root: Path) -> list[str]:
    msgs: list[str] = []

    kcal_path = root / MDSS_KCAL_C
    if not kcal_path.exists():
        kcal_path.write_text(MDSS_KCAL_SRC, encoding="utf-8")
        msgs.append("[tier3] Created drivers/video/fbdev/msm/mdss_kcal_ctrl.c")

    mk = root / MDSS_MK
    mk_s = mk.read_text(encoding="utf-8")
    if "mdss_kcal_ctrl.o" not in mk_s:
        mk_s += "\nobj-$(CONFIG_KCAL_CTRL) += mdss_kcal_ctrl.o\n"
        mk.write_text(mk_s, encoding="utf-8")
        msgs.append("[tier3] Added mdss_kcal_ctrl.o to drivers/video/fbdev/msm/Makefile")

    kc = root / MDSS_KC
    kc_s = kc.read_text(encoding="utf-8")
    if "config KCAL_CTRL" not in kc_s:
        entry = (
            "\nconfig KCAL_CTRL\n"
            "\tbool \"KCAL display color control\"\n"
            "\tdepends on FB_MSM_MDSS\n"
            "\tdefault y\n"
            "\thelp\n"
            "\t  Exposes /sys/devices/platform/kcal_ctrl.0/ for RGB, sat, val, cont, hue.\n"
        )
        if "\nendif" in kc_s:
            idx = kc_s.rfind("\nendif")
            kc_s = kc_s[:idx] + entry + kc_s[idx:]
        else:
            kc_s += entry
        kc.write_text(kc_s, encoding="utf-8")
        msgs.append("[tier3] Added CONFIG_KCAL_CTRL to drivers/video/fbdev/msm/Kconfig")

    pp = root / MDSS_PP_C
    pp_s = pp.read_text(encoding="utf-8")
    if "mdss_mdp_pp_kcal_update" not in pp_s:
        pp_s += "\n" + MDSS_PP_KCAL_HOOK
        pp.write_text(pp_s, encoding="utf-8")
        msgs.append("[tier3] Added mdss_mdp_pp_kcal_update() to mdss_mdp_pp.c")

    return msgs


def patch_sound_control(root: Path) -> list[str]:
    msgs: list[str] = []
    p = root / AUDIO_CDC_C
    s = p.read_text(encoding="utf-8")
    if "sound_control" in s:
        return ["[tier3] Sound Control already applied"]

    top_anchor = "static unsigned long rx_digital_gain_reg[] = {"
    if top_anchor not in s:
        raise RuntimeError("rx_digital_gain_reg not found")
    s = s.replace(top_anchor, SOUND_CONTROL_BLOCK + "\n" + top_anchor, 1)

    assign_anchor = "\tmsm_dig_cdc->codec = codec;"
    if assign_anchor not in s:
        raise RuntimeError("msm_dig_cdc->codec = codec; not found")
    s = s.replace(
        assign_anchor,
        assign_anchor + "\n\tsc_codec = codec;\n\tsc_init_sysfs();",
        1,
    )

    rx_anchor = (
        "\t\t/* apply the digital gain after the interpolator is enabled*/\n"
        "\t\tif ((w->shift) < ARRAY_SIZE(rx_digital_gain_reg))\n"
        "\t\t\tsnd_soc_write(codec,\n"
        "\t\t\t\t  rx_digital_gain_reg[w->shift],\n"
        "\t\t\t\t  snd_soc_read(codec,\n"
        "\t\t\t\t  rx_digital_gain_reg[w->shift])\n"
        "\t\t\t\t  );"
    )
    if rx_anchor in s:
        rx_new = (
            rx_anchor
            + "\n\t\tif (w->shift == 0 && sc_hp_l)\n"
            "\t\t\tsnd_soc_write(codec, MSM89XX_CDC_CORE_RX1_VOL_CTL_B2_CTL, (u8)sc_clamp_s8(sc_hp_l));\n"
            "\t\telse if (w->shift == 1 && sc_hp_r)\n"
            "\t\t\tsnd_soc_write(codec, MSM89XX_CDC_CORE_RX2_VOL_CTL_B2_CTL, (u8)sc_clamp_s8(sc_hp_r));\n"
            "\t\telse if (w->shift == 2 && sc_spk)\n"
            "\t\t\tsnd_soc_write(codec, MSM89XX_CDC_CORE_RX3_VOL_CTL_B2_CTL, (u8)sc_clamp_s8(sc_spk));"
        )
        s = s.replace(rx_anchor, rx_new, 1)
        msgs.append("[tier3] Hooked Sound Control gain re-apply on RX POST_PMU")

    p.write_text(s, encoding="utf-8")
    msgs.append("[tier3] Applied Sound Control to msm-digital-cdc-legacy.c")
    return msgs


def patch_fs_vmalloc(root: Path) -> list[str]:
    msgs: list[str] = []
    pat = re.compile(r"(__vmalloc\s*\([^;()]+,\s*[^;()]+),\s*PAGE_KERNEL\s*\)")
    for sub in ("fs/btrfs", "fs/hfs", "fs/hfsplus"):
        d = root / sub
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.c")):
            s = f.read_text(encoding="utf-8")
            new_s, n = pat.subn(r"\1)", s)
            if n:
                f.write_text(new_s, encoding="utf-8")
                msgs.append(f"[tier3] Fixed {n}x 3-arg __vmalloc in {sub}/{f.name}")
    return msgs



def patch_vm_defaults(root: Path) -> list[str]:
    msgs: list[str] = []

    vm = root / "mm/vmscan.c"
    vs = vm.read_text(encoding="utf-8")
    if "int vm_swappiness = 60;" in vs:
        vs = vs.replace("int vm_swappiness = 60;", "int vm_swappiness = 100;", 1)
        vm.write_text(vs, encoding="utf-8")
        msgs.append("[tier3] mm/vmscan.c: vm_swappiness 60 -> 100")
    elif "int vm_swappiness = 100;" in vs:
        msgs.append("[tier3] mm/vmscan.c: vm_swappiness already 100")

    dc = root / "fs/dcache.c"
    ds = dc.read_text(encoding="utf-8")
    old_dc = "int sysctl_vfs_cache_pressure __read_mostly = 100;"
    new_dc = "int sysctl_vfs_cache_pressure __read_mostly = 80;"
    if old_dc in ds:
        ds = ds.replace(old_dc, new_dc, 1)
        dc.write_text(ds, encoding="utf-8")
        msgs.append("[tier3] fs/dcache.c: vfs_cache_pressure 100 -> 80")
    elif new_dc in ds:
        msgs.append("[tier3] fs/dcache.c: vfs_cache_pressure already 80")

    pa = root / "mm/page_alloc.c"
    ps = pa.read_text(encoding="utf-8")
    if "ram_mb >= 3500 ? 12288" not in ps:
        old_pa = (
            "int __meminit init_per_zone_wmark_min(void)\n"
            "{\n"
            "\tunsigned long lowmem_kbytes;\n"
            "\tint new_min_free_kbytes;\n"
            "\n"
            "\tlowmem_kbytes = nr_free_buffer_pages() * (PAGE_SIZE >> 10);"
        )
        new_pa = (
            "int __meminit init_per_zone_wmark_min(void)\n"
            "{\n"
            "\tunsigned long lowmem_kbytes;\n"
            "\tunsigned long ram_mb;\n"
            "\tint new_min_free_kbytes;\n"
            "\n"
            "\tram_mb = totalram_pages >> (20 - PAGE_SHIFT);\n"
            "\tif (!extra_free_kbytes)\n"
            "\t\textra_free_kbytes = ram_mb >= 3500 ? 12288 :\n"
            "\t\t\t\t    ram_mb >= 2500 ? 8192 : 4096;\n"
            "\n"
            "\tlowmem_kbytes = nr_free_buffer_pages() * (PAGE_SIZE >> 10);"
        )
        if old_pa not in ps:
            raise RuntimeError("init_per_zone_wmark_min anchor not found in mm/page_alloc.c")
        ps = ps.replace(old_pa, new_pa, 1)
        pa.write_text(ps, encoding="utf-8")
        msgs.append("[tier3] mm/page_alloc.c: added RAM-based extra_free_kbytes (4/8/12 MB)")
    else:
        msgs.append("[tier3] mm/page_alloc.c: extra_free_kbytes already tuned")

    return msgs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kernel", type=Path)
    args = ap.parse_args()

    print(patch_boeffla(args.kernel))
    for m in patch_adreno_idler(args.kernel):
        print(m)
    for m in patch_kcal(args.kernel):
        print(m)
    for m in patch_sound_control(args.kernel):
        print(m)
    # Note: LineageOS 20 uses 3-arg __vmalloc; do not strip PAGE_KERNEL here.
    for m in patch_vm_defaults(args.kernel):
        print(m)


if __name__ == "__main__":
    main()
