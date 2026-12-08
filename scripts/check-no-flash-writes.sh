#!/bin/sh
# Fails the build if anything that can write SPI flash, MTD, or the U-Boot
# environment lands in the target rootfs. Brick-safety guard.
# Usage: check-no-flash-writes.sh <TARGET_DIR>
t=${1:?TARGET_DIR}
bad=0
for n in fw_setenv fw_printenv flashcp flash_erase flash_eraseall flash_unlock \
	flash_lock nandwrite nanddump mtd_debug ubiformat ubiattach mkfs.ubifs \
	armada370_nand_install.sh; do
	f=$(find "$t" -name "$n" \( -type f -o -type l \) 2>/dev/null | head -n 1)
	[ -n "$f" ] && { echo "check-no-flash-writes: forbidden $n at ${f#$t}" >&2; bad=1; }
done
if [ -e "$t/etc/fw_env.config" ]; then
	echo 'check-no-flash-writes: forbidden /etc/fw_env.config' >&2; bad=1
fi
if grep -rIlE '/dev/mtd|fw_setenv|flashcp|flash_erase' "$t/etc" "$t/usr/sbin" "$t/usr/libexec" 2>/dev/null; then
	echo 'check-no-flash-writes: script references flash/MTD tools (files above)' >&2; bad=1
fi
[ "$bad" = 0 ] && echo 'check-no-flash-writes: OK'
exit $bad
