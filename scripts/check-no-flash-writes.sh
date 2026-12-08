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
	ubimkvol ubiupdatevol mkfs.ubifs mkfs.jffs2 armada370_nand_install.sh
	flashrom devmem devmem2'
for tree in "$t" ${i:+"$i"}; do
	[ -d "$tree" ] || { echo "check-no-flash-writes: no $tree" >&2; exit 1; }
	for n in $names; do
		f=$(find "$tree" -name "$n" \( -type f -o -type l \) 2>/dev/null | head -n 1)
		[ -n "$f" ] && { echo "check-no-flash-writes: forbidden $n at ${f#$tree}" >&2; bad=1; }
	done
	if [ -e "$tree/etc/fw_env.config" ]; then
		echo "check-no-flash-writes: forbidden /etc/fw_env.config in $tree" >&2; bad=1
	fi
	# Every text file in the tree (scripts, configs, /usr/share included).
	if grep -rIlE '/dev/mtd|/dev/mem\b|fw_setenv|flashcp|flash_erase|nandwrite' "$tree" 2>/dev/null; then
		echo "check-no-flash-writes: text files above reference flash/MTD tools" >&2; bad=1
	fi
done
# BusyBox applets that touch flash or physical memory must be compiled out.
for bb in "$t/bin/busybox" ${i:+"$i/bin/busybox"}; do
	[ -x "$bb" ] || continue
	for a in flashcp flash_eraseall flash_lock flash_unlock nandwrite nanddump ubiattach ubimkvol ubirename devmem; do
		if strings "$bb" 2>/dev/null | grep -qx "$a"; then
			echo "check-no-flash-writes: $bb has applet $a" >&2; bad=1
		fi
	done
done
if [ -n "$k" ]; then
	"$(dirname "$0")/check-kernel-config.sh" "$k" || bad=1
fi
[ "$bad" = 0 ] && echo 'check-no-flash-writes: OK'
exit $bad
