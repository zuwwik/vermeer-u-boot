/* SPDX-License-Identifier: GPL-2.0+ */
#ifndef _POWER_UFS_SUPPLIES_H
#define _POWER_UFS_SUPPLIES_H

#include <dm/device.h>
#include <dm/device_compat.h>
#include <power/regulator.h>
#include <linux/errno.h>

/*
 * Verify inherited supply votes, with explicitly requested DT-bound setup.
 * Never lower a voltage, disable a rail, or guess missing constraints.
 */
static inline int ufs_prepare_supply(struct udevice *supply, bool configure)
{
	struct dm_regulator_uclass_plat *plat;
	int enabled, uv, ret;

	if (!supply)
		return 0;
	plat = dev_get_uclass_plat(supply);
	if (plat->min_uV <= 0 || plat->max_uV < plat->min_uV)
		return -EINVAL;
	enabled = regulator_get_enable(supply);
	if (enabled < 0)
		return enabled;
	uv = regulator_get_value(supply);
	if (uv < 0) {
		if (!configure || enabled || uv != -ENODATA)
			return uv;
		uv = 0;
	}
	if (uv > plat->max_uV)
		return -ERANGE;
	if (!configure && !enabled)
		return -EIO;
	if (uv < plat->min_uV) {
		if (!configure)
			return -ERANGE;
		if (enabled && !uv)
			return -ENODATA;
		ret = regulator_set_value(supply, plat->min_uV);
		if (ret)
			return ret;
	}
	if (!enabled) {
		ret = regulator_set_enable(supply, true);
		if (ret)
			return ret;
	}
	ret = regulator_get_enable(supply);
	if (ret <= 0)
		return ret < 0 ? ret : -EIO;
	uv = regulator_get_value(supply);
	if (uv < 0)
		return uv;
	if (uv < plat->min_uV || uv > plat->max_uV)
		return -ERANGE;
	dev_info(supply, "UFS supply vote: enabled, %d uV\n", uv);
	return 0;
}

#endif
