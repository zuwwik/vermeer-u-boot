// SPDX-License-Identifier: GPL-2.0+

#include <dm.h>
#include <misc.h>
#include <power/pmic.h>

#define SDAM_DATA_START	0x40
#define SDAM_SIZE	0x100

struct qcom_sdam_priv {
	u32 base;
};

static int qcom_sdam_read(struct udevice *dev, int offset, void *buf, int size)
{
	struct qcom_sdam_priv *priv = dev_get_priv(dev);
	u8 *data = buf;
	int i, ret;

	if (offset < SDAM_DATA_START || offset >= SDAM_SIZE ||
	    size < 0 || size > SDAM_SIZE - offset)
		return -EINVAL;

	for (i = 0; i < size; i++) {
		ret = pmic_reg_read(dev->parent, priv->base + offset + i);
		if (ret < 0)
			return ret;
		data[i] = ret;
	}

	return size;
}

static int qcom_sdam_write(struct udevice *dev, int offset, const void *buf, int size)
{
	struct qcom_sdam_priv *priv = dev_get_priv(dev);
	const u8 *data = buf;
	int i, ret;

	if (offset < SDAM_DATA_START || offset >= SDAM_SIZE ||
	    size < 0 || size > SDAM_SIZE - offset)
		return -EINVAL;

	for (i = 0; i < size; i++) {
		ret = pmic_reg_write(dev->parent, priv->base + offset + i, data[i]);
		if (ret)
			return ret;
	}

	return size;
}

static int qcom_sdam_probe(struct udevice *dev)
{
	struct qcom_sdam_priv *priv = dev_get_priv(dev);
	int ret;

	ret = dev_read_u32(dev, "reg", &priv->base);
	if (ret)
		return ret;
	if (priv->base > 0xff00 || (priv->base & 0xff))
		return -EINVAL;

	return 0;
}

static const struct misc_ops qcom_sdam_ops = {
	.read = qcom_sdam_read,
	.write = qcom_sdam_write,
};

static const struct udevice_id qcom_sdam_ids[] = {
	{ .compatible = "qcom,spmi-sdam" },
	{ }
};

U_BOOT_DRIVER(qcom_spmi_sdam) = {
	.name = "qcom_spmi_sdam",
	.id = UCLASS_MISC,
	.of_match = qcom_sdam_ids,
	.probe = qcom_sdam_probe,
	.priv_auto = sizeof(struct qcom_sdam_priv),
	.ops = &qcom_sdam_ops,
};
