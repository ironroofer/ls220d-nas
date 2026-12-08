#!/bin/sh
# Fails the build unless the FINAL kernel .config (after olddefconfig) has
# every symbol the LS220D needs, and nothing that could reach the SPI flash.
# Usage: check-kernel-config.sh <path/to/linux/.config>
set -eu
k=${1:?kernel .config}
[ -f "$k" ] || { echo "check-kernel-config: no $k" >&2; exit 1; }
bad=0

# Boot path, storage, network, board GPIOs, watchdog behaviour.
for s in MACH_ARMADA_370 ARM_APPENDED_DTB ARM_ATAG_DTB_COMPAT BLK_DEV_INITRD \
	DEVTMPFS SATA_MV AHCI_MVEBU BLK_DEV_SD EFI_PARTITION MSDOS_PARTITION \
	MVNETA MARVELL_PHY EXT4_FS BLK_DEV_MD MD_RAID1 \
	ORION_WATCHDOG WATCHDOG_HANDLE_BOOT_ENABLED \
	SENSORS_GPIO_FAN LEDS_GPIO KEYBOARD_GPIO INPUT_EVDEV \
	POWER_RESET_RESTART; do
	grep -qx "CONFIG_$s=y" "$k" || { echo "check-kernel-config: CONFIG_$s must be =y" >&2; bad=1; }
done
grep -qx 'CONFIG_WATCHDOG_OPEN_TIMEOUT=0' "$k" || { echo 'check-kernel-config: CONFIG_WATCHDOG_OPEN_TIMEOUT must be 0' >&2; bad=1; }
grep -qx 'CONFIG_LOCALVERSION="-armada370"' "$k" || { echo 'check-kernel-config: LOCALVERSION must be -armada370 (selects the armhf shim)' >&2; bad=1; }

# Flash safety: MTD explicitly off, and no other route to the SPI flash.
grep -qx '# CONFIG_MTD is not set' "$k" || { echo 'check-kernel-config: "# CONFIG_MTD is not set" missing' >&2; bad=1; }
for s in MTD MTD_SPI_NOR MTD_NAND MTD_RAW_NAND MTD_NAND_MARVELL MTD_UBI MTD_BLOCK \
	SPI_SPIDEV SPI_ORION DEVMEM; do
	if grep -qE "^CONFIG_$s=(y|m)" "$k"; then
		echo "check-kernel-config: CONFIG_$s must be off" >&2; bad=1
	fi
done

[ "$bad" = 0 ] && echo 'check-kernel-config: OK'
exit $bad
