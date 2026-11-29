#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0+
"""Build and package Vermeer U-Boot for the stock Android boot chain."""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
PAGE = 4096
LINUX_ARGS = ("earlycon clk_ignore_unused pd_ignore_unused "
              "plymouth.ignore-serial-consoles console=ttyGS0 "
              "console=tty0 root={root} rootwait rw bootconfig")


def run(command, **kwargs):
    subprocess.run([str(c) for c in command], check=True, **kwargs)


def align(value):
    return (value + PAGE - 1) // PAGE * PAGE


def check_arm64(data):
    if len(data) < 64 or data[56:60] != b"ARM\x64":
        raise ValueError("Missing ARM64 Image header")
    offset, size, flags = struct.unpack_from("<QQQ", data, 8)
    if offset != 0 or size < len(data) or not flags & 8:
        raise ValueError(f"Unexpected ARM64 header: {offset=:#x} {size=:#x} {flags=:#x}")


def check_boot(path, payload):
    data = path.read_bytes()
    if data[:8] != b"ANDROID!":
        raise ValueError(f"{path}: missing boot magic")
    kernel, ramdisk, _, header = struct.unpack_from("<4I", data, 8)
    if struct.unpack_from("<I", data, 40)[0] != 4 or header != 1584:
        raise ValueError(f"{path}: requires a real Android v4 mkbootimg")
    if ramdisk or struct.unpack_from("<I", data, 1580)[0]:
        raise ValueError(f"{path}: unexpected ramdisk or boot signature")
    if kernel != len(payload) or data[PAGE:PAGE + kernel] != payload:
        raise ValueError(f"{path}: kernel payload mismatch")
    if len(data) != PAGE + align(kernel):
        raise ValueError(f"{path}: bad page alignment")


def check_vendor(path, dtb):
    data = path.read_bytes()
    if data[:8] != b"VNDRBOOT":
        raise ValueError(f"{path}: missing vendor boot magic")
    if struct.unpack_from("<II", data, 8) != (4, PAGE):
        raise ValueError(f"{path}: wrong vendor boot version/page size")
    if struct.unpack_from("<I", data, 24)[0]:
        raise ValueError(f"{path}: unexpected vendor ramdisk")
    if struct.unpack_from("<II", data, 2096) != (2128, len(dtb)):
        raise ValueError(f"{path}: requires a real Android v4 mkbootimg")
    if data[PAGE:PAGE + len(dtb)] != dtb:
        raise ValueError(f"{path}: DTB payload mismatch")
    table_size, entries, _, bootconfig = struct.unpack_from("<4I", data, 2112)
    if table_size or entries or bootconfig:
        raise ValueError(f"{path}: unexpected vendor ramdisk table/bootconfig")
    if len(data) != PAGE + align(len(dtb)):
        raise ValueError(f"{path}: bad DTB alignment")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "output-vermeer")
    parser.add_argument("--dist", type=Path, default=ROOT / "dist-vermeer")
    parser.add_argument("--mkbootimg", type=Path, required=True,
                        help="AOSP system/tools/mkbootimg/mkbootimg.py")
    parser.add_argument("--initrd", type=Path, help="Optional generic Linux initramfs (ESP config version 2)")
    parser.add_argument("--cross-compile", default="aarch64-linux-gnu-")
    parser.add_argument("--jobs", type=int, default=os.cpu_count())
    parser.add_argument("--kernel", type=Path, help="Working Linux Image.gz")
    parser.add_argument("--linux-dtb", type=Path, help="Full Linux Vermeer DTB")
    parser.add_argument("--root-device", help="Explicit root= value for the supplied Linux rootfs")
    args = parser.parse_args()
    if args.initrd and not (args.kernel and args.linux_dtb):
        parser.error("--initrd requires --kernel and --linux-dtb")
    if bool(args.kernel) != bool(args.linux_dtb):
        parser.error("--kernel and --linux-dtb must be supplied together")
    if args.kernel and not args.root_device:
        parser.error("--root-device is required with --kernel; do not assume an old partition number")
    if args.root_device and any(c.isspace() or c in "\"'${};" for c in args.root_device):
        parser.error("--root-device must be a single root= value")
    output, dist = args.output.resolve(), args.dist.resolve()
    if dist.exists() and any(dist.iterdir()):
        parser.error("--dist must be empty; preserve previous builds separately")
    mkbootimg = args.mkbootimg.resolve(strict=True)
    packer = ([sys.executable, str(mkbootimg)] if mkbootimg.suffix == ".py"
              else [str(mkbootimg)])
    make = ["make", "-C", ROOT, f"O={output}",
            f"CROSS_COMPILE={args.cross_compile}"]
    run(make + ["xiaomi_vermeer_defconfig"])
    config = (output / ".config").read_text()
    for required in ("UFS", "UFS_QCOM", "UFS_PROTECT_CONFIG", "UFS_QCOM_HS_GEAR_1",
                     "HASH_VERIFY", "CMD_USB_MASS_STORAGE", "CMD_UMS_ABORT_KEYED"):
        if f"\nCONFIG_{required}=y\n" not in config:
            raise ValueError(f"Missing required board configuration: {required}")
    run(make + [f"-j{args.jobs}"])
    dist.mkdir(parents=True, exist_ok=True)

    for name in ("u-boot.bin", "u-boot-nodtb.bin"):
        data = (output / name).read_bytes()
        check_arm64(data)
        (dist / name).write_bytes(data)
        (dist / (name + ".gz")).write_bytes(gzip.compress(data, mtime=0))
    dtb = output / "u-boot.dtb"
    shutil.copyfile(dtb, dist / "sm8550-xiaomi-vermeer-uboot.dtb")

    def boot_image(kernel, destination, command_line):
        run(packer + ["--header_version", "4", "--pagesize", str(PAGE),
                      "--os_version", "12.0.0", "--os_patch_level", "2026-03-01",
                      "--kernel", kernel, "--cmdline", command_line,
                      "--output", destination])
        check_boot(destination, Path(kernel).read_bytes())

    def vendor_image(tree, destination):
        run(packer + ["--header_version", "4", "--pagesize", str(PAGE),
                      "--dtb", tree, "--vendor_boot", destination])
        check_vendor(destination, Path(tree).read_bytes())

    # Use one control DT supplied through vendor_boot, so ABL can update it.
    # An embedded DT is an alternative for diagnosis, not the default pair.
    boot_image(dist / "u-boot.bin.gz", dist / "boot-embedded-dtb.img", "console=tty0")
    boot_image(dist / "u-boot-nodtb.bin.gz", dist / "boot_b.img",
               "console=tty0")
    vendor_image(dtb, dist / "vendor_boot_b.img")

    if args.kernel:
        kernel = args.kernel.resolve(strict=True)
        if args.initrd and not 0 < args.initrd.stat().st_size <= 0x8000000:
            raise ValueError("Initramfs exceeds the board's reserved 128 MiB ramdisk buffer")
        linux_dtb = args.linux_dtb.resolve(strict=True)
        image = gzip.decompress(kernel.read_bytes())
        check_arm64(image)
        if len(kernel.read_bytes()) > 0x8000000 or len(image) > 0x4000000:
            raise ValueError("Linux image exceeds the allocated load/decompression buffers")
        if linux_dtb.stat().st_size > 0x1f0000:
            raise ValueError("Linux DTB leaves insufficient space for runtime fixups")
        # Keep the full Linux DT separate from the U-Boot control DT.
        boot = dist / "linux-rootfs/boot"
        (boot / "extlinux").mkdir(parents=True)
        (boot / "vermeer").mkdir(parents=True)
        shutil.copyfile(kernel, boot / "vermeer/Image.gz")
        shutil.copyfile(linux_dtb, boot / "vermeer/sm8550-xiaomi-vermeer.dtb")
        initrd_entry = ""
        if args.initrd:
            shutil.copyfile(args.initrd, boot / "vermeer/initramfs.img")
            initrd_entry = "  INITRD /boot/vermeer/initramfs.img\n"
        cmdline = LINUX_ARGS.format(root=args.root_device)
        (boot / "extlinux/extlinux.conf").write_text(
            "DEFAULT linux\nTIMEOUT 30\n\nLABEL linux\n"
            "  MENU LABEL Vermeer Linux\n"
            "  LINUX /boot/vermeer/Image.gz\n"
            "  FDT /boot/vermeer/sm8550-xiaomi-vermeer.dtb\n" + initrd_entry +
            f"  APPEND {cmdline}\n")
        restore = dist / "restore-linux"
        restore.mkdir()
        boot_image(kernel, restore / "boot.img",
                   f"console=ttyGS0 console=tty0 root={args.root_device} rootwait rw bootconfig")
        vendor_image(linux_dtb, restore / "vendor_boot.img")

        esp = dist / "esp/EFI/vermeer"
        (esp / "linux").mkdir(parents=True)
        shutil.copyfile(kernel, esp / "linux/Image.gz")
        shutil.copyfile(linux_dtb, esp / "linux/sm8550-xiaomi-vermeer.dtb")
        initrd_config = ""
        config_version = 1
        if args.initrd:
            shutil.copyfile(args.initrd, esp / "linux/initramfs.img")
            initrd_config = "linux_initrd_sha256=" + hashlib.sha256(args.initrd.read_bytes()).hexdigest() + "\n"
            config_version = 2
        kernel_hash = hashlib.sha256(kernel.read_bytes()).hexdigest()
        dtb_hash = hashlib.sha256(linux_dtb.read_bytes()).hexdigest()
        # Version 1 boots directly; version 2 verifies and passes the generic initrd.
        linux_args = cmdline.removesuffix(" bootconfig")
        (esp / "boot.env").write_text(
            f"vermeer_config_version={config_version}\n"
            f"linux_args={linux_args}\n"
            f"linux_kernel_sha256={kernel_hash}\n"
            f"linux_dtb_sha256={dtb_hash}\n" + initrd_config)

    def capture(command):
        return subprocess.check_output(command, cwd=ROOT, text=True).strip()

    manifest = {
        "board": "xiaomi,vermeer", "soc": "qcom,sm8550",
        "source_commit": capture(["git", "rev-parse", "HEAD"]),
        "source_dirty": bool(capture(["git", "status", "--porcelain"])),
        "compiler": capture([args.cross_compile + "gcc", "-dumpfullversion"]),
        "mkbootimg_sha256": hashlib.sha256(mkbootimg.read_bytes()).hexdigest(),
        "boot_header_version": 4, "page_size": PAGE,
        "installation_slot": "b",
        "boot_image": "boot_b.img", "vendor_boot_image": "vendor_boot_b.img",
        "control_dtb_sha256": hashlib.sha256(dtb.read_bytes()).hexdigest(),
        "linux_kernel_sha256": hashlib.sha256(kernel.read_bytes()).hexdigest() if args.kernel else None,
        "linux_dtb_sha256": hashlib.sha256(linux_dtb.read_bytes()).hexdigest() if args.kernel else None,
        "linux_initrd_sha256": hashlib.sha256(args.initrd.read_bytes()).hexdigest() if args.initrd else None,
        "hardware_validated": False,
        "ufs_read_only_policy": False,
        "ufs_protect_config": True,
        "ufs_link_policy": "hs-g1-one-lane",
        "ufs_max_transfer_bytes": 65536,
        "ufs_supply_policy": "prepare-from-dt",
        "automatic_storage_boot": True,
        "linux_menu": True,
        "usb_mass_storage": "lun0-read-write",
        "ufs_max_luns": 6,
        "root_device": args.root_device,
    }
    (dist / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    if args.kernel:
        payload_manifest = {
            "format_version": 2 if args.initrd else 1,
            "linux_kernel_sha256": manifest["linux_kernel_sha256"],
            "linux_dtb_sha256": manifest["linux_dtb_sha256"],
            "linux_initrd_sha256": manifest["linux_initrd_sha256"],
            "root_device": args.root_device,
        }
        (esp / "manifest.json").write_text(json.dumps(payload_manifest, indent=2) + "\n")
    sums = []
    for path in sorted(dist.rglob("*")):
        if path.is_file():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            sums.append(f"{digest}  {path.relative_to(dist)}\n")
    (dist / "SHA256SUMS").write_text("".join(sums))
    print(f"Validated ABL v4 boot images written to {dist}")


if __name__ == "__main__":
    main()
