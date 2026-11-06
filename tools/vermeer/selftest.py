#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0+
"""Run the actual PHY callbacks with mocked PMIC, regulator and clock I/O."""

from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def block(source, marker, declaration=False):
    pos = source.index(marker)
    start = source.rfind("\n", 0, pos) + 1
    opening = source.index("{", pos)
    depth, end = 1, opening + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end + int(declaration)]


def main():
    repeater = (ROOT / "drivers/phy/qcom/phy-qcom-pmic-eusb2-repeater.c").read_text()
    core = (ROOT / "drivers/phy/qcom/phy-qcom-snps-eusb2.c").read_text()
    board = (ROOT / "arch/arm/mach-snapdragon/board.c").read_text()
    poll = (ROOT / "include/linux/iopoll.h").read_text()
    poll = poll[poll.index("#define read_poll_timeout"):poll.index("#define readx_poll_sleep_timeout")]
    defines = "\n".join(re.findall(r"^#define EUSB2_[^\n]+|^#define RPTR_OK[^\n]+|^#define CLK_19P2M_EN[^\n]+",
                                    repeater, re.M))
    declarations = (block(repeater, "struct qcom_pmic_eusb2 {", True) + "\n" +
                    block(core, "struct qcom_snps_eusb2_phy_priv {", True))
    functions = "\n".join(block(source, name + "(") for source, names in (
        (repeater, ("qcom_pmic_eusb2_exit", "qcom_pmic_eusb2_init", "qcom_pmic_eusb2_set_mode")),
        (core, ("qcom_snps_eusb2_supply_enable", "qcom_snps_eusb2_phy_init",
                "qcom_snps_eusb2_phy_exit", "qcom_snps_eusb2_phy_set_mode",
                "qcom_snps_eusb2_phy_power_on", "qcom_snps_eusb2_phy_power_off")),
        (board, ("get_cmdline_option",)),
    ) for name in names)
    preamble = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <errno.h>
typedef uint8_t u8; typedef uint32_t u32;
#define __iomem
#define BIT(n) (1U << (n))
#define ARRAY_SIZE(x) (sizeof(x) / sizeof((x)[0]))
struct udevice { void *priv; int id; };
struct phy { struct udevice *dev; };
struct clk { int unused; };
struct reset_ctl_bulk { int unused; };
enum phy_mode { PHY_MODE_USB_HOST, PHY_MODE_USB_DEVICE };
static void *dev_get_priv(struct udevice *d) { return d->priv; }
static unsigned long ticks;
static unsigned long timer_get_us(void) { return ticks += 10; }
static void udelay(unsigned int n) { ticks += n; }
#define time_after(a,b) ((long)((b)-(a)) < 0)
static bool enabled[2], tune;
static unsigned char regs[65536];
static int supply_fail = -1, write_fail, writes, read_error;
static int init_error, exit_error, mode_value, clk_error, reset_error, usb_error;
static bool clock_on, reset_on;
static int regulator_set_enable_if_allowed(struct udevice *d, bool on)
{
    if (!d) return 0;
    if (on && d->id == supply_fail) return -EIO;
    enabled[d->id] = on; return 0;
}
static int pmic_reg_write(struct udevice *d, unsigned int r, u8 v)
{
    (void)d; assert(r < sizeof(regs));
    if (++writes == write_fail) return -EIO;
    regs[r] = v; return 0;
}
static int pmic_reg_read(struct udevice *d, unsigned int r)
{ (void)d; assert(r < sizeof(regs)); return read_error ? read_error : regs[r]; }
static int dev_read_u8(struct udevice *d, const char *name, u8 *v)
{ (void)d; if (!tune) return -ENOENT; *v = strstr(name,"amplitude") ? 15 : 7; return 0; }
static int generic_phy_init(struct phy *p) { (void)p; return init_error; }
static int generic_phy_exit(struct phy *p) { (void)p; return exit_error; }
static int generic_phy_set_mode(struct phy *p, enum phy_mode mode, int submode)
{ (void)p; (void)submode; mode_value = mode; return 0; }
static int clk_prepare_enable(struct clk *c)
{ (void)c; if (clk_error) return clk_error; clock_on = true; return 0; }
static void clk_disable_unprepare(struct clk *c) { (void)c; clock_on = false; }
static int reset_deassert_bulk(struct reset_ctl_bulk *r)
{ (void)r; if (reset_error) return reset_error; reset_on = false; return 0; }
static int reset_assert_bulk(struct reset_ctl_bulk *r) { (void)r; reset_on = true; return 0; }
static int qcom_snps_eusb2_usb_init(struct phy *p) { (void)p; return usb_error; }
'''
    harness = r'''
int main(void)
{
    struct udevice supplies[2] = {{.id=0}, {.id=1}}, pmic={0}, dev={0};
    struct qcom_pmic_eusb2 r = {.pmic=&pmic, .vdd18=&supplies[0],
                               .vdd3=&supplies[1], .base=0xfd00};
    struct qcom_snps_eusb2_phy_priv c = {.vdd=&supplies[0], .vdda12=&supplies[1]};
    struct phy phy = {.dev=&dev};
    char output[8] = "guard";
    int i;
    dev.priv=&r; regs[0xfd08]=0x80; tune=true;
    assert(!qcom_pmic_eusb2_init(&phy));
    assert(enabled[0] && enabled[1]);
    assert(regs[0xfd46]==0x80 && regs[0xfd51]==15 && regs[0xfd54]==3);
    assert(regs[0xfd57]==7 && regs[0xfd53]==7);
    assert(!qcom_pmic_eusb2_set_mode(&phy,PHY_MODE_USB_HOST,0));
    assert(regs[0xfde8]==0x40 && regs[0xfded]==0x40);
    assert(!qcom_pmic_eusb2_set_mode(&phy,PHY_MODE_USB_DEVICE,0));
    assert(!regs[0xfde8] && !regs[0xfded]);
    assert(qcom_pmic_eusb2_set_mode(&phy,9,0)==-EINVAL);
    assert(!qcom_pmic_eusb2_exit(&phy) && !enabled[0] && !enabled[1]);
    for (i=0;i<2;i++) {
        supply_fail=i; writes=0;
        assert(qcom_pmic_eusb2_init(&phy)==-EIO);
        assert(!enabled[0] && !enabled[1] && !writes);
    }
    supply_fail=-1;
    for (i=1;i<=5;i++) {
        write_fail=i; writes=0;
        assert(qcom_pmic_eusb2_init(&phy)==-EIO);
        assert(!enabled[0] && !enabled[1]);
    }
    write_fail=0; writes=0; read_error=-EIO;
    assert(qcom_pmic_eusb2_init(&phy)==-EIO && !enabled[0] && !enabled[1]);
    read_error=0; regs[0xfd08]=0;
    assert(qcom_pmic_eusb2_init(&phy)==-ETIMEDOUT && !enabled[0] && !enabled[1]);
    regs[0xfd08]=0x80; tune=false;
    assert(!qcom_pmic_eusb2_init(&phy) && regs[0xfd51]==8 && regs[0xfd57]==5);
    assert(!qcom_pmic_eusb2_exit(&phy));

    dev.priv=&c;
    for(i=0;i<2;i++) {
        supply_fail=i;
        assert(qcom_snps_eusb2_phy_init(&phy)==-EIO && !enabled[0] && !enabled[1]);
    }
    supply_fail=-1; init_error=-EIO;
    assert(qcom_snps_eusb2_phy_init(&phy)==-EIO && !enabled[0] && !enabled[1]);
    init_error=0;
    assert(!qcom_snps_eusb2_phy_init(&phy) && enabled[0] && enabled[1]);
    assert(!qcom_snps_eusb2_phy_set_mode(&phy,PHY_MODE_USB_DEVICE,0));
    assert(mode_value==PHY_MODE_USB_DEVICE);
    clk_error=-EIO; assert(qcom_snps_eusb2_phy_power_on(&phy)==-EIO && !clock_on);
    clk_error=0; reset_error=-EIO;
    assert(qcom_snps_eusb2_phy_power_on(&phy)==-EIO && !clock_on);
    reset_error=0; usb_error=-EIO;
    assert(qcom_snps_eusb2_phy_power_on(&phy)==-EIO && !clock_on && reset_on);
    usb_error=0;
    assert(!qcom_snps_eusb2_phy_power_on(&phy) && clock_on && !reset_on);
    assert(!qcom_snps_eusb2_phy_power_off(&phy) && !clock_on && reset_on);
    exit_error=-EIO;
    assert(qcom_snps_eusb2_phy_exit(&phy)==-EIO && !enabled[0] && !enabled[1]);
    assert(!qcom_snps_eusb2_supply_enable(NULL,true));

    assert(get_cmdline_option("foo=bar","serial=",output,8)==-ENOENT);
    assert(!strcmp(output,"guard"));
    assert(!get_cmdline_option("serial=12345","serial=",output,8));
    assert(!strcmp(output,"12345"));
    assert(!get_cmdline_option("serial=12 foo=3","serial=",output,8));
    assert(!strcmp(output,"12"));
    assert(get_cmdline_option("serial=12345678","serial=",output,8)==-ENOSPC);
    assert(!strcmp(output,"12"));
    assert(get_cmdline_option("serial=1","serial=",output,0)==-EINVAL);
    return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix="vermeer-uboot-test-") as directory:
        source, binary = Path(directory) / "test.c", Path(directory) / "test"
        source.write_text("\n".join((preamble, defines, poll, declarations, functions, harness)))
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-parameter", "-Wno-sign-compare",
                        "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                        str(source), "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True)
    print("PASS: PM8550B tuning, mode changes, supply/write/read failures and timeout unwind")
    print("PASS: eUSB2 clock/reset/repeater failures unwind supplies and clocks")
    print("PASS: absent, final and oversized command-line options preserve buffer bounds")


if __name__ == "__main__":
    main()
