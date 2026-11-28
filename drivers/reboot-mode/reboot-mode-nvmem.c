// SPDX-License-Identifier: GPL-2.0+
/*
 * Copyright (C) 2022 Sean Anderson <sean.anderson@seco.com>
 */

#include <dm.h>
#include <nvmem.h>
#include <reboot-mode/reboot-mode.h>
#include <asm/unaligned.h>

/**
 * struct nvmem_reboot_mode_priv - Private data for the nvmem reboot mode device
 * @cell: The nvmem cell to store the mode in
 */
struct nvmem_reboot_mode_priv {
	struct nvmem_cell cell;
};

static int reboot_mode_get(struct udevice *dev, u32 *mode)
{
	struct nvmem_reboot_mode_priv *priv = dev_get_priv(dev);
	u8 data[sizeof(*mode)] = {};
	int ret;

	ret = nvmem_cell_read(&priv->cell, data, priv->cell.size);
	if (!ret)
		*mode = get_unaligned_le32(data);

	return ret;
}

static int reboot_mode_set(struct udevice *dev, u32 mode)
{
	struct nvmem_reboot_mode_priv *priv = dev_get_priv(dev);
	u8 data[sizeof(mode)];

	if (priv->cell.size < sizeof(mode) && mode >= BIT(priv->cell.size * 8))
		return -ERANGE;
	put_unaligned_le32(mode, data);

	return nvmem_cell_write(&priv->cell, data, priv->cell.size);
}

static const struct reboot_mode_ops nvmem_reboot_mode_ops = {
	.get = reboot_mode_get,
	.set = reboot_mode_set,
};

static int reboot_mode_probe(struct udevice *dev)
{
	struct nvmem_reboot_mode_priv *priv = dev_get_priv(dev);
	int ret;

	ret = nvmem_cell_get_by_name(dev, "reboot-mode", &priv->cell);
	if (ret)
		return ret;
	if (!priv->cell.size || priv->cell.size > sizeof(u32))
		return -EINVAL;

	return 0;
}

static const struct udevice_id nvmem_reboot_mode_ids[] = {
	{ .compatible = "nvmem-reboot-mode" },
	{ }
};

U_BOOT_DRIVER(nvmem_reboot_mode) = {
	.name = "nvmem-reboot-mode",
	.id = UCLASS_REBOOT_MODE,
	.of_match = nvmem_reboot_mode_ids,
	.probe = reboot_mode_probe,
	.priv_auto = sizeof(struct nvmem_reboot_mode_priv),
	.ops = &nvmem_reboot_mode_ops,
};
