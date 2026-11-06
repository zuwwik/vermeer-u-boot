// SPDX-License-Identifier: GPL-2.0-only
/*
 * Qualcomm PM8550B eUSB2 repeater.
 * Based on Linux phy-qcom-eusb2-repeater.c, copyright 2023 Linaro Limited.
 */

#include <dm.h>
#include <generic-phy.h>
#include <linux/bitops.h>
#include <linux/iopoll.h>
#include <power/pmic.h>
#include <power/regulator.h>

#define EUSB2_RPTR_STATUS		0x08
#define RPTR_OK				BIT(7)
#define EUSB2_EN_CTL1			0x46
#define EUSB2_RPTR_EN			BIT(7)
#define EUSB2_TUNE_IUSB2			0x51
#define EUSB2_TUNE_HSDISC			0x53
#define EUSB2_TUNE_SQUELCH_U		0x54
#define EUSB2_TUNE_USB2_PREEM		0x57
#define EUSB2_FORCE_EN_5			0xe8
#define EUSB2_FORCE_VAL_5			0xed
#define CLK_19P2M_EN			BIT(6)

struct qcom_pmic_eusb2 {
	struct udevice *pmic;
	struct udevice *vdd18;
	struct udevice *vdd3;
	u32 base;
};

static int qcom_pmic_eusb2_exit(struct phy *phy)
{
	struct qcom_pmic_eusb2 *priv = dev_get_priv(phy->dev);
	int ret, err;

	ret = regulator_set_enable_if_allowed(priv->vdd3, false);
	err = regulator_set_enable_if_allowed(priv->vdd18, false);

	return ret ?: err;
}

static int qcom_pmic_eusb2_init(struct phy *phy)
{
	static const struct {
		unsigned int reg;
		const char *property;
		u8 value;
	} tuning[] = {
		{ EUSB2_TUNE_IUSB2, "qcom,tune-usb2-amplitude", 0x8 },
		{ EUSB2_TUNE_SQUELCH_U, NULL, 0x3 },
		{ EUSB2_TUNE_USB2_PREEM, "qcom,tune-usb2-preem", 0x5 },
	};
	struct qcom_pmic_eusb2 *priv = dev_get_priv(phy->dev);
	u8 value;
	int ret, status, i;

	ret = regulator_set_enable_if_allowed(priv->vdd18, true);
	if (ret)
		return ret;

	ret = regulator_set_enable_if_allowed(priv->vdd3, true);
	if (ret)
		goto disable_vdd18;

	ret = pmic_reg_write(priv->pmic, priv->base + EUSB2_EN_CTL1,
			     EUSB2_RPTR_EN);
	if (ret)
		goto disable_supplies;

	for (i = 0; i < ARRAY_SIZE(tuning); i++) {
		value = tuning[i].value;
		if (tuning[i].property)
			dev_read_u8(phy->dev, tuning[i].property, &value);
		ret = pmic_reg_write(priv->pmic, priv->base + tuning[i].reg,
				     value);
		if (ret)
			goto disable_supplies;
	}

	if (!dev_read_u8(phy->dev, "qcom,tune-usb2-disc-thres", &value)) {
		ret = pmic_reg_write(priv->pmic, priv->base + EUSB2_TUNE_HSDISC,
				     value);
		if (ret)
			goto disable_supplies;
	}

	ret = read_poll_timeout(pmic_reg_read, status,
				status < 0 || (status & RPTR_OK), 10, 5000,
				priv->pmic, priv->base + EUSB2_RPTR_STATUS);
	if (!ret && status < 0)
		ret = status;
	if (!ret)
		return 0;

disable_supplies:
	regulator_set_enable_if_allowed(priv->vdd3, false);
disable_vdd18:
	regulator_set_enable_if_allowed(priv->vdd18, false);
	return ret;
}

static int qcom_pmic_eusb2_set_mode(struct phy *phy, enum phy_mode mode,
				    int submode)
{
	struct qcom_pmic_eusb2 *priv = dev_get_priv(phy->dev);
	u8 value;
	int ret;

	switch (mode) {
	case PHY_MODE_USB_HOST:
		value = CLK_19P2M_EN;
		break;
	case PHY_MODE_USB_DEVICE:
		value = 0;
		break;
	default:
		return -EINVAL;
	}

	ret = pmic_reg_write(priv->pmic, priv->base + EUSB2_FORCE_EN_5, value);
	if (ret)
		return ret;

	return pmic_reg_write(priv->pmic, priv->base + EUSB2_FORCE_VAL_5, value);
}

static int qcom_pmic_eusb2_probe(struct udevice *dev)
{
	struct qcom_pmic_eusb2 *priv = dev_get_priv(dev);
	int ret;

	priv->pmic = dev->parent;
	ret = dev_read_u32(dev, "reg", &priv->base);
	if (ret)
		return ret;

	ret = device_get_supply_regulator(dev, "vdd18-supply", &priv->vdd18);
	if (ret)
		return ret;

	return device_get_supply_regulator(dev, "vdd3-supply", &priv->vdd3);
}

static const struct phy_ops qcom_pmic_eusb2_ops = {
	.init = qcom_pmic_eusb2_init,
	.exit = qcom_pmic_eusb2_exit,
	.set_mode = qcom_pmic_eusb2_set_mode,
};

static const struct udevice_id qcom_pmic_eusb2_ids[] = {
	{ .compatible = "qcom,pm8550b-eusb2-repeater" },
	{ }
};

U_BOOT_DRIVER(qcom_pmic_eusb2_repeater) = {
	.name = "qcom-pmic-eusb2-repeater",
	.id = UCLASS_PHY,
	.of_match = qcom_pmic_eusb2_ids,
	.ops = &qcom_pmic_eusb2_ops,
	.probe = qcom_pmic_eusb2_probe,
	.priv_auto = sizeof(struct qcom_pmic_eusb2),
};
