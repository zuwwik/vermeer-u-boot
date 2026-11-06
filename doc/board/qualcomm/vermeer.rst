.. SPDX-License-Identifier: GPL-2.0+

Xiaomi Redmi K70 / POCO F6 Pro (Vermeer)
=======================================

This target chainloads U-Boot from the stock Qualcomm ABL using an Android
boot image. XBL, ABL, TrustZone and the partition table are not replaced.
The bootloader must already be unlocked.

This installation uses slot B for Linux. All installation and restore
commands below explicitly address ``boot_b`` and ``vendor_boot_b``.

The initial port provides:

* ABL's 1440 x 3200 simple framebuffer and a volume/power button menu.
* SM8550 UFS, its reset GPIO and board-specific RPMh power supplies.
* USB 2.0 device mode, the SNPS PHY and PM8550B eUSB2 repeater.
* Optional USB ACM console and RAM-only fastboot diagnostics.
* Standard extlinux boot from the Linux root filesystem on UFS.
* PSCI reset and poweroff.

This is a bring-up target. Host compilation, image-format checks and mocked
PHY failure tests do not establish that it boots on hardware. Display,
USB enumeration, UFS access and the Linux handoff need a device test.

Building
--------

The upstream base for this port is U-Boot 2027.01-rc1, commit
``feb8913982e4462c01fd914271f92254a25dc101``.

Build tools include an AArch64 GCC toolchain, make, bison, flex, Python 3,
OpenSSL and GnuTLS development files. The device tree compiler and mkimage
are built by U-Boot. Python/SWIG DT bindings are not required by this target.

::

    make O=output-vermeer CROSS_COMPILE=aarch64-linux-gnu- xiaomi_vermeer_defconfig
    make O=output-vermeer CROSS_COMPILE=aarch64-linux-gnu- -j8
    python3 tools/vermeer/selftest.py

For Android v4 packaging, use AOSP ``system/tools/mkbootimg``. The packaging
script checks the actual v4 header sizes, page boundaries and payloads;
an older tool that only writes a v4 version number into a v3 header is
rejected. A reference revision is
``d2bb0af5ba6d3198a3e99529c97eda1be0b5a093``.

::

    git clone https://android.googlesource.com/platform/system/tools/mkbootimg
    git -C mkbootimg checkout d2bb0af5ba6d3198a3e99529c97eda1be0b5a093
    python3 tools/vermeer/build.py \
        --mkbootimg mkbootimg/mkbootimg.py \
        --kernel /path/to/working/Image.gz \
        --linux-dtb /path/to/working/sm8550-xiaomi-vermeer.dtb

``--dist`` selects an empty output directory. The default is
``dist-vermeer``. Kernel/DTB arguments are optional, but must be supplied
together to generate the Linux rootfs files and direct-Linux restore images.
The kernel must match the modules already installed on the phone.

Trying U-Boot
-------------

``boot.img`` contains gzipped ``u-boot.bin``, including the U-Boot control
DTB. This allows a temporary test with the stock fastboot implementation:

::

    fastboot getvar current-slot
    fastboot set_active b
    fastboot boot dist-vermeer/boot.img

This command does not install U-Boot. The built-in DT uses the Qualcomm
SMEM RAM partition table. If this path fails, the separate-DTB alternative
uses ``boot-external-dtb.img`` with the generated ``vendor_boot.img``. The
latter must be provided by ABL and is a separate installation path, not a
prerequisite for the first temporary test.

The U-Boot control DT is deliberately limited to bootloader hardware. It
must not replace the complete Linux DTB used for cameras, audio, modem,
fingerprint and other peripherals.

Without a valid extlinux configuration the boot attempt falls back to the
menu. Hold Volume Down during startup to enter it directly. Use volume
keys to move and Power to select. The USB console is opt-in because its
upstream ACM implementation waits for the host to open the port. Normal
Linux boot does not depend on a cable or an open terminal.

For the console, select ``USB console`` and connect on the host:

::

    picocom -b 115200 --imap lfcrlf /dev/ttyACM0

In U-Boot fastboot mode, ``fastboot oem log`` retrieves the console buffer.
``fastboot oem run`` can execute diagnostic U-Boot commands. Storage flashing
is disabled in this build; U-Boot's upstream fastboot backend does not
support UFS flashing. This restriction does not apply to ABL's fastboot.

Linux boot files
----------------

The generated ``linux-rootfs/boot`` contains the supplied kernel, the full
Linux DTB and ``extlinux/extlinux.conf``. Copy its contents into ``/boot``
on the phone's Linux root filesystem, preserving any existing files first.
The default kernel command line uses ``root=/dev/sda30``; change it using
``--root-device`` when packaging for a different partition layout.

The control DT uses 150 MHz UFS AXI/UniPro clocks. The full Linux DT retains
the operating points from the supplied kernel build.

Installing and restoring
-----------------------

Only after a successful temporary boot and Linux handoff, the same image
can be installed with ``fastboot flash boot_b dist-vermeer/boot.img``.
The self-contained image includes its control DTB and does not require
replacing ``vendor_boot_b``.

The alternative external-DTB installation uses both
``boot-external-dtb.img`` as ``boot_b`` and ``vendor_boot.img`` as
``vendor_boot_b``. Install this matching pair from ABL fastboot:

::

    fastboot flash boot_b dist-vermeer/boot-external-dtb.img
    fastboot flash vendor_boot_b dist-vermeer/vendor_boot.img
    fastboot set_active b
    fastboot reboot

The full Linux DTB is loaded separately from ``/boot`` by extlinux.
Keep the known-working direct-Linux pair available when testing the port.

When kernel inputs were supplied, ``restore-linux/boot.img`` and
``restore-linux/vendor_boot.img`` reproduce the direct Linux boot path:

::

    fastboot flash boot_b dist-vermeer/restore-linux/boot.img
    fastboot flash vendor_boot_b dist-vermeer/restore-linux/vendor_boot.img
    fastboot set_active b
    fastboot reboot

These restore images contain the supplied Linux kernel/DTB, not an Android
firmware backup. They do not change the Linux root filesystem or modules.
