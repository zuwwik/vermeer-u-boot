// SPDX-License-Identifier: GPL-2.0+
/*
 * Copyright (C) 2022 Sean Anderson <sean.anderson@seco.com>
 */

#include <i2c_eeprom.h>
#include <linker_lists.h>
#include <misc.h>
#include <nvmem.h>
#include <rtc.h>
#include <dm/device_compat.h>
#include <dm/ofnode.h>
#include <dm/read.h>
#include <dm/uclass.h>
#include <asm/unaligned.h>
#include <linux/bitops.h>

static int nvmem_cell_raw_read(struct nvmem_cell *cell, void *buf, size_t size)
{
	dev_dbg(cell->nvmem, "%s: off=%u size=%zu\n", __func__, cell->offset, size);
	if (size != cell->size)
		return -EINVAL;

	switch (cell->nvmem->driver->id) {
	case UCLASS_I2C_EEPROM:
		return i2c_eeprom_read(cell->nvmem, cell->offset, buf, size);
	case UCLASS_MISC: {
		int ret = misc_read(cell->nvmem, cell->offset, buf, size);

		if (ret < 0)
			return ret;
		if (ret != size)
			return -EIO;
		return 0;
	}
	case UCLASS_RTC:
		return dm_rtc_read(cell->nvmem, cell->offset, buf, size);
	default:
		return -ENOSYS;
	}
}

static int nvmem_cell_raw_write(struct nvmem_cell *cell, const void *buf, size_t size)
{
	dev_dbg(cell->nvmem, "%s: off=%u size=%zu\n", __func__, cell->offset, size);
	if (size != cell->size)
		return -EINVAL;

	switch (cell->nvmem->driver->id) {
	case UCLASS_I2C_EEPROM:
		return i2c_eeprom_write(cell->nvmem, cell->offset, buf, size);
	case UCLASS_MISC: {
		int ret = misc_write(cell->nvmem, cell->offset, buf, size);

		if (ret < 0)
			return ret;
		if (ret != size)
			return -EIO;
		return 0;
	}
	case UCLASS_RTC:
		return dm_rtc_write(cell->nvmem, cell->offset, buf, size);
	default:
		return -ENOSYS;
	}
}

int nvmem_cell_read(struct nvmem_cell *cell, void *buf, size_t size)
{
	u8 data[sizeof(u32)] = {};
	u32 value;
	int ret;

	if (!cell->bit_length)
		return nvmem_cell_raw_read(cell, buf, size);
	if (size != cell->size || size > sizeof(data))
		return -EINVAL;

	ret = nvmem_cell_raw_read(cell, data, size);
	if (ret)
		return ret;

	value = get_unaligned_le32(data) >> cell->bit_offset;
	value &= GENMASK(cell->bit_length - 1, 0);
	put_unaligned_le32(value, data);
	memcpy(buf, data, size);

	return 0;
}

int nvmem_cell_write(struct nvmem_cell *cell, const void *buf, size_t size)
{
	u8 data[sizeof(u32)] = {};
	u32 value, old, mask;
	int ret;

	if (!cell->bit_length)
		return nvmem_cell_raw_write(cell, buf, size);
	if (size != cell->size || size > sizeof(data))
		return -EINVAL;

	memcpy(data, buf, size);
	value = get_unaligned_le32(data);
	mask = GENMASK(cell->bit_length - 1, 0);
	if (value & ~mask)
		return -ERANGE;

	ret = nvmem_cell_raw_read(cell, data, size);
	if (ret)
		return ret;

	old = get_unaligned_le32(data);
	old &= ~(mask << cell->bit_offset);
	put_unaligned_le32(old | (value << cell->bit_offset), data);

	return nvmem_cell_raw_write(cell, data, size);
}

/**
 * nvmem_get_device() - Get an nvmem device for a cell
 * @node: ofnode of the nvmem device
 * @cell: Cell to look up
 *
 * Try to find a nvmem-compatible device by going through the nvmem interfaces.
 *
 * Return:
 * * 0 on success
 * * -ENODEV if we didn't find anything
 * * A negative error if there was a problem looking up the device
 */
static int nvmem_get_device(ofnode node, struct nvmem_cell *cell)
{
	int i, ret;
	enum uclass_id ids[] = {
		UCLASS_I2C_EEPROM,
		UCLASS_MISC,
		UCLASS_RTC,
	};

	for (i = 0; i < ARRAY_SIZE(ids); i++) {
		ret = uclass_get_device_by_ofnode(ids[i], node, &cell->nvmem);
		if (!ret)
			return 0;
		if (ret != -ENODEV && ret != -EPFNOSUPPORT)
			return ret;
	}

	return -ENODEV;
}

int nvmem_cell_get_by_index(struct udevice *dev, int index,
			    struct nvmem_cell *cell)
{
	fdt_addr_t offset;
	fdt_size_t size = FDT_SIZE_T_NONE;
	int ret;
	struct ofnode_phandle_args args;
	ofnode par;

	dev_dbg(dev, "%s: index=%d\n", __func__, index);

	ret = dev_read_phandle_with_args(dev, "nvmem-cells", NULL, 0, index,
					 &args);
	if (ret)
		return ret;

	par = ofnode_get_parent(args.node);
	if (ofnode_device_is_compatible(par, "fixed-layout"))
		par = ofnode_get_parent(par);

	ret = nvmem_get_device(par, cell);
	if (ret)
		return ret;

	offset = ofnode_get_addr_size_index_notrans(args.node, 0, &size);
	if (offset == FDT_ADDR_T_NONE || size == FDT_SIZE_T_NONE) {
		dev_dbg(cell->nvmem, "missing address or size for %s\n",
			ofnode_get_name(args.node));
		return -EINVAL;
	}

	cell->offset = offset;
	cell->size = size;
	cell->bit_offset = 0;
	cell->bit_length = 0;
	if (ofnode_read_prop(args.node, "bits", NULL)) {
		u32 bits[2];

		ret = ofnode_read_u32_array(args.node, "bits", bits, ARRAY_SIZE(bits));
		if (ret)
			return ret;
		if (!bits[1] || size > sizeof(u32) || bits[0] >= size * 8 ||
		    bits[1] > size * 8 - bits[0])
			return -EINVAL;
		cell->bit_offset = bits[0];
		cell->bit_length = bits[1];
	}
	return 0;
}

int nvmem_cell_get_by_name(struct udevice *dev, const char *name,
			   struct nvmem_cell *cell)
{
	int index;

	dev_dbg(dev, "%s, name=%s\n", __func__, name);

	index = dev_read_stringlist_search(dev, "nvmem-cell-names", name);
	if (index < 0)
		return index;

	return nvmem_cell_get_by_index(dev, index, cell);
}
