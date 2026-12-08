#!/bin/sh
# Fails the build if anything that can write SPI flash, MTD, or the U-Boot
# environment lands in the target rootfs (whole tree) or the initrd tree.
# Brick-safety guard.
# Usage: check-no-flash-writes.sh <TARGET_DIR> [kernel .config] [initrd dir]
t=${1:?TARGET_DIR}
k=${2:-}
i=${3:-}
bad=0
names='fw_setenv fw_printenv flashcp flash_erase flash_eraseall flash_unlock
	flash_lock nandwrite nanddump nandtest mtd_debug mtdinfo ubiformat ubiattach
	ubimkvol ubiupdatevol ubidetach ubirmvol ubirsvol ubirename mkfs.ubifs mkfs.jffs2 armada370_nand_install.sh
	flashrom devmem devmem2'
for tree in "$t" ${i:+"$i"}; do
	[ -d "$tree" ] || { echo "check-no-flash-writes: no $tree" >&2; exit 1; }
	for n in $names; do
		f=$(find "$tree" -name "$n" \( -type f -o -type l \) 2>/dev/null | head -n 1)
		[ -n "$f" ] && { echo "check-no-flash-writes: forbidden $n at ${f#$tree}" >&2; bad=1; }
	done
	# The kernel has no module loader (CONFIG_MODULES off): no .ko may ship.
	f=$(find "$tree" -name '*.ko' -o -name '*.ko.*' 2>/dev/null | head -n 1)
	[ -n "$f" ] && { echo "check-no-flash-writes: kernel module ${f#$tree} shipped; the kernel has no module support" >&2; bad=1; }
	if [ -e "$tree/etc/fw_env.config" ]; then
		echo "check-no-flash-writes: forbidden /etc/fw_env.config in $tree" >&2; bad=1
	fi
	# Every file in the tree, ELF binaries and libraries included (grep -a):
	# nothing may name an MTD device or a flash/U-Boot-env tool.
	if grep -rlaE '/dev/mtd|fw_setenv|fw_env|flashcp|flash_erase|nandwrite|ubiupdatevol' "$tree" 2>/dev/null; then
		echo "check-no-flash-writes: files above reference flash/MTD tools" >&2; bad=1
	fi
	# /dev/mem: only the three tools that read it for hardware info (the
	# kernel has DEVMEM off, so it does not exist; check-kernel-config.sh).
	if grep -rlaE '/dev/mem\b' "$tree" 2>/dev/null | grep -vE '/(lscpu|mdadm|mdmon)$'; then
		echo "check-no-flash-writes: files above reference /dev/mem" >&2; bad=1
	fi
done
# BusyBox applets that touch flash or physical memory must be compiled out,
# in every BusyBox binary of either tree (not just bin/busybox).
for tree in "$t" ${i:+"$i"}; do
	# shellcheck disable=SC2044  # build-tree paths, no whitespace
	for bb in $(find "$tree" -type f -perm -u+x 2>/dev/null); do
		grep -qa 'BusyBox v' "$bb" 2>/dev/null || continue
		for a in flashcp flash_eraseall flash_lock flash_unlock nandwrite nanddump \
			ubiattach ubidetach ubimkvol ubirmvol ubirsvol ubiupdatevol ubirename devmem; do
			if strings "$bb" 2>/dev/null | grep -qx "$a"; then
				echo "check-no-flash-writes: $bb has applet $a" >&2; bad=1
			fi
		done
	done
done
if [ -n "$k" ]; then
	"$(dirname "$0")/check-kernel-config.sh" "$k" || bad=1
fi
[ "$bad" = 0 ] && echo 'check-no-flash-writes: OK'
exit $bad
