.. SPDX-License-Identifier: GPL-2.0+

Xiaomi Redmi K70 / POCO F6 Pro (Vermeer)
=======================================

This target runs U-Boot after the stock Qualcomm ABL and loads Linux from
UFS. It supports the inherited 1440 x 3200 framebuffer, volume/power keys,
USB 2.0 Fastboot and a USB ACM console. The bootloader must be unlocked.

Storage and power
-----------------

The board uses UFS with HS-G1, Rate B, one lane and requests of
at most 64 KiB. Six normal LUNs are exposed. Persistent UFS configuration
writes, including changes to bRefClkFreq, are rejected. The device's
reference clock must match the 38.4 MHz host clock before entering HS mode.

``u-boot,ufs-supply-init`` enables initialization within the board DT's
regulator limits. ``u-boot,keep-firmware-interconnect`` preserves ABL's
interconnect votes: this target does not use another SoC's interconnect
provider. Controller DMA is stopped before Linux starts; the PHY power
domain remains enabled for the kernel to reinitialize.

The usable RAM map comes from ABL. Firmware reserved-memory regions are
excluded from the allocator even when they cross a hole between RAM banks.
The U-Boot control tree and the Linux device tree are separate files.

Building
--------

Use an AArch64 GCC toolchain, make, bison, flex, Python 3, and the OpenSSL
and GnuTLS development libraries. The packaging tool requires AOSP's
``system/tools/mkbootimg`` with boot header version 4 support.

::

    make O=output-vermeer CROSS_COMPILE=aarch64-linux-gnu- xiaomi_vermeer_defconfig
    make O=output-vermeer CROSS_COMPILE=aarch64-linux-gnu- -j8

To build and package the loader and an existing Linux kernel::

    python3 tools/vermeer/build.py \
        --output output-vermeer --dist dist-vermeer \
        --mkbootimg /path/to/mkbootimg.py \
        --kernel /path/to/Image.gz \
        --linux-dtb /path/to/sm8550-xiaomi-vermeer.dtb \
        --root-device PARTUUID=<linux-root-partition-uuid>

``--dist`` must name an empty directory. The kernel and full Linux DTB must
match the modules and hardware support installed in the root filesystem.
The supplied kernel must support mounting its root filesystem directly;
this configuration does not load an initramfs.

Boot files
----------

Copy the contents of ``dist-vermeer/esp`` to the FAT partition named
``esp``. The resulting files are::

    /EFI/vermeer/boot.env
    /EFI/vermeer/manifest.json
    /EFI/vermeer/linux/Image.gz
    /EFI/vermeer/linux/sm8550-xiaomi-vermeer.dtb

U-Boot locates this partition by its GPT name on LUN 0. It imports only the
Linux configuration fields, rejects missing fields or an unsupported version
and verifies both payloads with SHA-256 before booting. File reads are bounded
by the allocated buffers. The root partition is specified explicitly in boot.env;
it does not depend on a fixed Linux device number.

An optional generic initramfs can be supplied with ``--initrd``. This creates
ESP configuration version 2 with ``linux_initrd_sha256``. The loader verifies
the image before passing it to ``booti`` with its saved byte count. Its size
is limited to the 128 MiB buffer reserved by the Qualcomm LMB allocator;
no fixed address from another board is used. Version 1 configurations remain
supported and continue to boot without an initramfs.

The default menu entry prefers ``/EFI/vermeer/linux-7.4/boot.env`` and loads
the kernel, DTB and optional initramfs from that directory. If that
configuration is absent, U-Boot uses the layout above. The ``Gentoo Linux
7.2`` entry selects the original layout explicitly. A present but invalid
configuration fails verification.

The menu boots Linux after 30 seconds. Volume keys move the selection and the
power key selects it. Holding Volume Down during startup opens the menu without
a countdown. Fastboot, USB console, shell, board information, reset and poweroff
are available from the same menu.

``Reboot to bootloader`` stores the DT's bootloader reboot reason in PMIC
SDAM and resets into the stock Qualcomm bootloader. It does not change the
active slot or Android boot-control metadata.

USB storage exposes the main UFS LUN with read and write access, including
its GPT and partitions. This is the disk normally named ``/dev/sda`` in Linux.
Unmount or eject its volumes on the computer before pressing the power key
to return to the menu. Initializing USB storage does not require an ESP or
a Linux boot configuration. Persistent UFS configuration changes, device
formatting and sanitizing remain blocked by the UFS driver.

The USB console waits for a host serial connection. It exposes the U-Boot
shell through a CDC ACM serial port at 115200 baud. Fastboot supports RAM
downloads and diagnostic commands; it is not a UFS flashing backend.

Trying and installing
---------------------

Use the stock Fastboot implementation for a temporary boot::

    fastboot boot dist-vermeer/boot-embedded-dtb.img

This file contains U-Boot and its control DTB. A split installation is also
packaged as ``boot_b.img`` and ``vendor_boot_b.img``. Keep verified backups
of both existing partitions before replacing them.

The installation target is B. This loader does not switch slots or modify
boot-control metadata. For persistent installation, the firmware must
consider B bootable and successful; otherwise ABL's retry policy can select
its fallback slot. Confirm the active slot and its metadata before installing.

``restore-linux`` contains direct Linux boot images made from the supplied
kernel and Linux DTB. They are independent of the loader's control tree.
