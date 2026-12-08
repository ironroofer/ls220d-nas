# LS220D NAS firmware (Buildroot 2025.08.1)

Lightweight file server for a Buffalo LinkStation LS220D (Marvell Armada 370,
88F6707, 256 MB RAM, two SATA disks). This tree is the defconfig, kernel
fragment, rootfs overlay, and image scripts. It does not modify
`Buildroot_for_Buffalo/`.

> **Status (IT, 2026-12-08):** first draft by Grok Build, reviewed and
> corrected by IT, then built on Linux. Second pass (branch `review-fixes`)
> folds in the free ChatGPT and Claude reviews (issues #2-#24). **Never
> flashed.** Read *Flash-safety plan* first: step one is a mandatory
> spare-disk boot test, because nobody has yet shown that the stock U-Boot
> reads this partition layout.

Place this directory next to `scripts/` inside `Buildroot_for_Buffalo`, extract
`buildroot-2025.08.1` beside it, and build from that extracted tree. Paths in
the defconfig (`../ls220d-nas/...`, `../kernel/armada370/`, `../scripts/`) are
relative to `buildroot-2025.08.1/`.

## What you get

- Samba 4, SMB3 only, two shares (`share`, `timemachine`), `vfs_fruit` and
  `vfs_streams_xattr`. No AD DC, no winbind, no printing, no `nmbd`.
- Avahi static advertisements for `_smb._tcp`, `_adisk._tcp`, and
  `_device-info._tcp`. No D-Bus.
- OpenSSH, root, public-key only. No SSH client.
- RAID1 (metadata 1.2) for the data volume and swap. Root and boot are
  duplicated plain filesystems, not RAID. See below.
- `smartd` and `mdadm --monitor` share `/usr/libexec/nas-alert`.
- `ntpd` from BusyBox. This board has no RTC.
- Fan, power LED, and power button from the LS220D device tree.
- Read-only `http://<lan-ip>:8080/status.json`.
- Read-only ext4 root. Persistent state lives on `/srv/.nas-config`.

## Design

**BusyBox init, not systemd or OpenRC.** systemd plus journald and udev will
not stay under a 60 MB idle budget on 256 MB. OpenRC is lighter but the
project helpers in `scripts/functions.sh` (`mdadm_setup`, `network_setup`,
`getty_setup`) only special-case systemd and OpenRC, and this image does not
call those helpers. The cost is that we own `inittab` and the `S*` scripts.
Device nodes come from devtmpfs. Drivers the initrd needs are built-in.

**Root is read-only ext4, not squashfs.** The initrd's `/init` is this
tree's `board/initrd-init` (it replaces upstream `initrd_init`, issue #19).
It finds the root by the UUID baked into the initrd from `rootfs.ext2`,
tries `sda2` then `sdb2`, accepts a candidate only if it mounts read-only
and has `/sbin/init`, and opens a rescue shell (serial) instead of panicking
if nothing mounts. It retries the UUID match while the disks appear (no delay
when the matching root is already there), and only falls back to "any root"
(with a warning) once both partitions exist or 8 s after the first one (20 s
at most), so a slow second disk does not make it boot the old root. Nothing
but `sda2`/`sdb2` is ever considered. Then `switch_root`. A squashfs has no such UUID.
`BR2_TARGET_GENERIC_REMOUNT_ROOTFS_RW` is unset, and `inittab` does not
remount `/`. `/run`, `/tmp`, and `/var` are tmpfs, created by `nas-boot`
before `rcS`. They are not in `fstab`: a later `mount -a` of tmpfs on `/var`
would hide the Samba bind mount.

**Root is not RAID.** The initrd does not assemble md at all. Metadata 1.0 or 0.90 would expose the ext4
superblock on a raw member, and a UUID lookup would mount one disk and skip the
array. So each disk's partition 2 is a plain ext4 copy of `rootfs.ext2` (same
UUID, label `BRROOT`). The initrd mounts one of them read-only. (Upstream
`initrd_init`'s last-resort `PARTLABEL=BRROOT` lookup returns both disks at
once and ends in a kernel panic; that is why this tree has its own init.)
`BR2_PACKAGE_UTIL_LINUX_BINARIES` is set so that `blkid -p -o value -s UUID`
in the initrd is util-linux (BusyBox `blkid` does not take those options).

**Boot is not RAID either.** Stock U-Boot 2011.12 does `ext2load ide 0:1`.
It does not understand md, and it only tries disk 0 partition 1. Partition 1
on both disks is a small ext3 with the same `uImage.buffalo` and
`initrd.buffalo`. `nas-update` writes both. `/boot` is mounted
**read-only** (U-Boot does not replay an ext3 journal); `nas-update`
remounts it rw only while it writes. A dead disk 0 does not fail over
to disk 1; swap the disks or use U-Boot recovery.

**Data and swap are RAID1, metadata 1.2.** `nas-boot` runs
`mdadm --examine --scan` into `/run/mdadm.conf` and assembles after
`switch_root`. `/srv` is ext4 label `BRDATA`. Swap is emergency only
(`vm.swappiness=1`).

**No D-Bus.** Avahi is built `--disable-dbus` (the daemon does not select
D-Bus; libdns_sd compatibility would). Samba is built `--disable-avahi`
because that flag needs both D-Bus and Avahi. Publishing is the static file
`/etc/avahi/services/nas.service`. `BR2_PACKAGE_AVAHI_AUTOIPD` is unset so
the autoipd init script is not installed.

**Time Machine records.** `adVF=0x82` is SMB (0x02) plus Time Machine (0x80).
`adVN=timemachine` must match the share name. `model=TimeCapsule8,119` is the
Finder icon macOS already knows; it does not change the protocol. SMB3_00 is
the floor because Time Machine needs SMB3. The quota
`fruit:time machine max size = 1100G` is in `smb.conf`, which is bind-mounted
from `/srv/.nas-config/smb.conf`, so the number survives a reflash.

**Clock.** The LS220D device tree has no Ricoh `rs5c372` (that node is on
LS410D/LS421D). The clock comes up at the epoch. BusyBox `ntpd` steps when
the offset is over a second and keeps retrying. Chrony is more code for the
same job on a board with no RTC. `/usr/sbin/nas-ntp` waits for a default
route, then runs `ntpd`.

**SSH is root, keys only.** `BR2_TARGET_ENABLE_ROOT_LOGIN` is unset and
post-build sets the shadow entry to `root:*` (no usable password; `!` would
make OpenSSH refuse key logins too). An empty password with login
left enabled would be passwordless login. There is no second admin user and
no doas/sudo: one key-only account is less code and less RAM. `nas` is a
locked Unix user (`/sbin/nologin`) that owns the shares; its Samba password
is created later with `smbpasswd -a nas` and is not in the image.
`authorized_keys` is installed at build time from `board/authorized_keys`
(gitignored). Copy `board/authorized_keys.example` and put a public key in
it. Host keys are generated on first boot and stored under
`/srv/.nas-config/ssh/`.

**Two TLS libraries.** OpenSSH and curl use OpenSSL. Samba selects GnuTLS.
Leaving either out breaks that package. curl is only for the optional
webhook; it is not a resident daemon. BusyBox wget is not built with HTTPS:
`busybox.mk` does not link OpenSSL for `FEATURE_WGET_OPENSSL`.

**C++ is on only because smartmontools depends on `BR2_INSTALL_LIBSTDCPP`.**
No Python, no cups, no ACL package (Samba is built without ACL support), no
Docker, ZFS, iSCSI, or sysbench. glibc is required: Samba in this Buildroot
does not build against musl.

**Fan and buttons.** One shell loop, `/usr/sbin/nas-housekeeping`, reads
`smartctl -n standby` (exit 2 means standby: do not spin the disk up) and
writes the gpio-fan cooling state. The device tree speed map is 0 / 1850 /
2600 / 3500 RPM at `cur_state` 0 / 1 / 2 / 3, so state 0 is off. The loop
starts at state 1 and never goes below 1 (IT change: the fan is never
stopped, because nothing else cools the SoC). The power slide
switch is `KEY_ESC` on `gpio-keys`. **Its shutdown trigger ships disabled**
(`triggers.d/power.conf.disabled`, issue #15): which switch position sends
value 1 is unverified, and wrong polarity would power the box off at boot.
(The first draft's file was named `power`; triggerhappy only reads `*.conf`,
so it never fired anyway.) `S10triggerhappy` does not start `thd` until a
`*.conf` exists. To enable it, capture the real events first
(`hexdump -C /dev/input/eventN` while moving the switch both ways), then
rename the file to `power.conf`. The function button does nothing.
The fan loop reads SMART attribute 194, falls back to 190, and runs at least
state 2 if an awake disk gives no reading. The device tree's
`restart-poweroff` node means `poweroff` restarts the SoC into U-Boot. There
is no micon to cut the supply. Clean shutdown here means sync, stop writers,
unmount, then that restart.

**Status page.** BusyBox `httpd` is enabled only in `board/busybox.fragment`,
not via `BR2_PACKAGE_BUSYBOX_HTTPD` (that package option installs a stock
script on `0.0.0.0`). `nas-httpd` waits for an `eth0` address and binds
`httpd -p <that-ip>:8080`. `/status.json` is a shell CGI. It reports
hostname, uptime, load, memory, `/srv` usage, md state, per-disk SMART health
and temperature, whether `smbd` / `avahi-daemon` / `sshd` are running, and
the last alert. It has no write actions.

**Watchdog (issue #16).** `orion_wdt` plus BusyBox `watchdog -T 60 -t 10`,
**opt-in**: `S15watchdog` starts the daemon only if
`/srv/.nas-config/watchdog.enable` exists. Early-boot risk: if U-Boot leaves
the watchdog armed, the box must be fed during the initrd, `fsck` and md
assembly, before any userspace daemon runs. The kernel covers that window:
`orion_wdt` probe marks a bootloader-armed watchdog `WDOG_HW_RUNNING`, and
`CONFIG_WATCHDOG_HANDLE_BOOT_ENABLED=y` with `CONFIG_WATCHDOG_OPEN_TIMEOUT=0`
makes the watchdog core ping it until userspace opens `/dev/watchdog`
(both enforced by `scripts/check-kernel-config.sh`). Residual, untested risk:
a U-Boot timeout shorter than the time from kernel start to `orion_wdt`
probe. Enable the daemon only after several clean boots and a RAID resync.

**Image hook.** `board/post-image.sh` (`set -eu`) checks the upstream pin,
sources `../scripts/functions.sh`, swaps `board/initrd-init` into upstream
`generate_initrd`, and calls `gen_appended_uImage`, `generate_initrd_uboot`,
`bootfs_dtb_copy`, and `create_image`. The upstream helpers are not
`set -e` clean, so they run with `-e` off and their outputs are checked
afterwards by `scripts/check-images.sh` (U-Boot header magic, header and data
CRC, type, load/entry `0x8000`; initrd `/UUID` equals the `rootfs.ext2`
UUID; initrd `/init` is ours) and `check-no-flash-writes.sh` on the initrd
tree. Any failure fails the build. It does not call `common_finish` (that copies
`~/buildroot_keep` and Debian imports). Do not set
`BR2_ROOTFS_PRE_BUILD_SCRIPT` to `common_prebuild.sh`. The kernel fragment
sets `CONFIG_LOCALVERSION="-armada370"` so `functions.sh` picks
`custom/armhf_shim`. The DTB appended to the uImage is
`armada-370-linkstation-ls220d`, not the Terastation DTB in the upstream
defconfig. U-Boot does not load a separate DTB.

`create_image` also writes a small two-partition `output/images/disk.img`.
That file is a side effect of the project helper. It is not the 2 TB layout
below. Install by partitioning the real disks.

## RAM budget

Target is under 60 MB of userspace at idle with Samba idle. These are
estimates, not measurements on the board:

| Process | Rough RSS |
| --- | --- |
| `smbd` idle | 18–25 MB |
| `avahi-daemon` (no D-Bus) | ~2 MB |
| `sshd` (one daemon, no session) | 2–3 MB |
| `smartd` | 3–4 MB |
| `mdadm --monitor` | < 1 MB |
| `ntpd`, `httpd`, fan loop, `thd` | ~1 MB together |

About 35–45 MB before the page cache (estimate; see the QEMU measurement in
*Review changes*). No `haveged`: since Linux 5.4 the in-kernel jitter
entropy collector initialises `getrandom()` within a second or two of boot,
so first-boot `ssh-keygen` does not block. The kernel is `CC_OPTIMIZE_FOR_SIZE`,
`HZ_250`, no NEON, no highmem, no CIFS/NFS/ZFS/btrfs/XFS.

e2fsprogs installs its full tool set (Samba selects the package). That costs
rootfs space, not idle RAM.

## Partition layout

GPT, 1 MiB alignment, on **each** 2 TB disk. The project's initrd also looks
for partition names `BRBOOT` and `BRROOT` if the UUID search fails, so keep
those names.

| Part | Size | Type | Name | Use |
| --- | --- | --- | --- | --- |
| 1 | 512 MiB | 8300 | BRBOOT | ext3, not RAID. U-Boot reads disk 0 only. |
| 2 | 768 MiB | 8300 | BRROOT | ext4 image, read-only, same bytes on both disks |
| 3 | 512 MiB | FD00 | BRSWAP | RAID1 metadata 1.2, swap |
| 4 | rest | FD00 | BRDATA | RAID1 metadata 1.2, ext4 `/srv` |

The root image is 256 MiB (`BR2_TARGET_ROOTFS_EXT2_SIZE`). The partition is
larger so a later image can grow. Do not `resize2fs`: the next `dd` of a
256 MiB image would leave a stale tail, and the UUID must stay the one baked
into the initrd.

Boot ext3 must be readable by U-Boot 2011.12. A current `mkfs.ext3` may turn
on `metadata_csum`, `64bit`, `orphan_file`, or `extents`. Use the `mke2fs`
line in the install section.

**Unverified, brick-gating (issues #9, #10):** nobody has shown that this
unit's stock U-Boot resolves `ide 0:1` on a pure-GPT disk, or that its
`ext2load` reads this ext3 (block size 4096, 128-byte inodes, journal). Linux
reading the disk proves nothing about U-Boot. The Debian_on_Buffalo
installer uses GPT on these units, and upstream `create_image` only adds a
hybrid MBR for other SoC families, which suggests GPT works; that is
inference. The mandatory spare-disk test in *Flash-safety plan* settles it
before any production disk is touched. If `ext2load` fails there, try a
hybrid MBR exposing partition 1 (`sgdisk --hybrid 1 /dev/sdX`) on the
**spare** disk and test again; record the result here.

`/srv/.nas-config` holds what must survive a reflash:

- `smb.conf` (seeded from the image on first boot)
- `samba/` (tdbsam, machine password state)
- `ssh/` (host keys and `authorized_keys`)
- `alert.conf` (`WEBHOOK_URL=`, no SMTP credentials)
- `logs/alert.log`
- `hostname` (optional, one line)

`nas-boot` bind-mounts those files over the copies on the read-only root.
If `/srv` is missing it generates host keys under `/run` and SSH identity
changes on every boot.

A custom hostname is applied by bind-mounting `/srv/.nas-config/hostname`
over `/etc/hostname` before `inittab` runs `hostname -F`. The DHCP client
still sends the name in `/etc/network/interfaces`, which stays `ls220d`
unless you change the overlay and rebuild.

## Build

On a Linux x86_64 host, from `Buildroot_for_Buffalo`:

```sh
tar -xf buildroot-2025.08.1.tar.xz
# ls220d-nas/ must sit next to scripts/ and kernel/
cp ls220d-nas/board/authorized_keys.example ls220d-nas/board/authorized_keys
# put one public key line into ls220d-nas/board/authorized_keys
cd buildroot-2025.08.1
make defconfig BR2_DEFCONFIG=../ls220d-nas/configs/ls220d_nas_defconfig
make
```

Host tools the image step calls: `bash`, `sgdisk` (gdisk), `mke2fs`,
`blkid`, `uuidgen`, `cpio`, `rsync`, `gzip`, `readelf`. `mkimage` is built
as host-uboot-tools. Buildroot itself needs a normal native toolchain, make,
patch, and wget or curl.

Useful outputs in `output/images/`:

- `uImage.buffalo` — shim + zImage + LS220D DTB
- `initrd.buffalo` — project initrd with this root UUID
- `rootfs.ext2` — the read-only root
- `disk.img` — ignore for a real install

**Upstream pin (issue #24).** This tree was reviewed against
Buildroot_for_Buffalo commit `9ce7481640dfc0b54b20c504d389562fd79b2385`
(`git checkout 9ce7481640dfc0b54b20c504d389562fd79b2385`).
`scripts/check-upstream-pin.sh` fails the build if the checkout is another
commit, has local changes under `scripts/ custom/ kernel/ patches/`, or if
`scripts/functions.sh` / `custom/armhf_shim` do not match their pinned
SHA256. `LS220D_ALLOW_UNPINNED=1` overrides it for a deliberate, re-reviewed
bump.

**Build acceptance checks (fatal):**

- `scripts/check-kernel-config.sh` on the final `output/build/linux-*/.config`
  (after `olddefconfig`): every required symbol `=y` (SATA_MV, AHCI_MVEBU,
  MVNETA, MARVELL_PHY, EXT4_FS, BLK_DEV_MD, MD_RAID1, DEVTMPFS,
  ORION_WATCHDOG, WATCHDOG_HANDLE_BOOT_ENABLED, SENSORS_GPIO_FAN, LEDS_GPIO,
  KEYBOARD_GPIO, ARM_APPENDED_DTB, ARM_ATAG_DTB_COMPAT, MACH_ARMADA_370,
  EFI/MSDOS partitions, RD_GZIP, TMPFS, BINFMT_ELF/SCRIPT, the serial console
  (SERIAL_8250, _CONSOLE, _DW, SERIAL_OF_PLATFORM: the Armada 370 UART is
  `snps,dw-apb-uart`), THERMAL_HWMON, ...), `# CONFIG_MTD is not set`, and
  MTD_SPI_NOR, MTD_NAND*, MTD_UBI, SPI_SPIDEV, SPI_ORION, DEVMEM, MODULES,
  DEVKMEM (removed in 5.13, so "absent or off"), DEVPORT, KEXEC, KEXEC_FILE
  all off. `EXT3_FS` is not asserted: in 6.12 it is a stub, `/boot` (ext3) is
  served by `EXT4_FS=y`. With no module loader, `check-no-flash-writes.sh`
  also fails on any shipped `.ko` (after changing the kernel config, remove a
  stale `output/target/lib/modules`).
- `scripts/check-no-flash-writes.sh`: whole target tree and the initrd tree.
- `scripts/check-images.sh`: see *Image hook*.

## First install

Do this from the Debian installer or a rescue shell on the LS220D, with both
disks visible and **no array you still need**. This destroys the disks.

**Identify the disks by serial first (issue #17).** Device names are not
bay numbers and can change between boots.

```sh
lsblk -d -o NAME,MODEL,SERIAL,SIZE      # write down which serial is in which bay
cat /proc/mdstat                         # stop anything assembled on these disks:
# mdadm --stop /dev/mdX   (for each array listed; unmount first)
SERIAL_A=WD-XXXXXXXXXXXX                 # type the serial you expect in bay 1
SERIAL_B=WD-YYYYYYYYYYYY                 # and in bay 2
A=$(readlink -f /dev/disk/by-id/ata-*"$SERIAL_A" | grep -v part)
B=$(readlink -f /dev/disk/by-id/ata-*"$SERIAL_B" | grep -v part)
echo "bay1=$A bay2=$B"
[ "$A" = /dev/sda ] && [ "$B" = /dev/sdb ] || { echo 'STOP: serials do not match sda/sdb'; exit 1; }
grep -qE '^(sda|sdb)' /proc/mdstat && { echo 'STOP: an array is still using these disks'; exit 1; }
grep -qE '^/dev/sd[ab]' /proc/mounts && { echo 'STOP: something on these disks is mounted'; exit 1; }
```

Only continue if all three checks passed.

```sh
sgdisk --zap-all /dev/sda
sgdisk -a 2048 \
  -n 1:2048:+512M -t 1:8300 -c 1:BRBOOT \
  -n 2:0:+768M   -t 2:8300 -c 2:BRROOT \
  -n 3:0:+512M   -t 3:FD00 -c 3:BRSWAP \
  -n 4:0:0       -t 4:FD00 -c 4:BRDATA \
  /dev/sda
sgdisk --zap-all /dev/sdb
sgdisk -a 2048 \
  -n 1:2048:+512M -t 1:8300 -c 1:BRBOOT \
  -n 2:0:+768M   -t 2:8300 -c 2:BRROOT \
  -n 3:0:+512M   -t 3:FD00 -c 3:BRSWAP \
  -n 4:0:0       -t 4:FD00 -c 4:BRDATA \
  /dev/sdb

mke2fs -t ext3 -L BRBOOT -b 4096 -I 128 -O none,has_journal,filetype,sparse_super /dev/sda1
mke2fs -t ext3 -L BRBOOT -b 4096 -I 128 -O none,has_journal,filetype,sparse_super /dev/sdb1

dd if=rootfs.ext2 of=/dev/sda2 bs=4M
dd if=rootfs.ext2 of=/dev/sdb2 bs=4M
sync

mdadm --create /dev/md0 --level=1 --raid-devices=2 --metadata=1.2 \
  /dev/sda3 /dev/sdb3
mkswap -L BRSWAP /dev/md0

mdadm --create /dev/md1 --level=1 --raid-devices=2 --metadata=1.2 \
  /dev/sda4 /dev/sdb4
mkfs.ext4 -L BRDATA /dev/md1

mount /dev/sda1 /mnt
cp uImage.buffalo initrd.buffalo /mnt/
umount /mnt
mount /dev/sdb1 /mnt
cp uImage.buffalo initrd.buffalo /mnt/
umount /mnt
```

Optional, so the first boot already trusts your key even if the image was
built without `board/authorized_keys`:

```sh
mkdir -p /mnt
mount /dev/md1 /mnt
mkdir -p /mnt/.nas-config/ssh
install -m 600 authorized_keys /mnt/.nas-config/ssh/authorized_keys
umount /mnt
```

Reboot. U-Boot loads `ide 0:1`. After SSH works:

```sh
smbpasswd -a nas
```

Clients use `\\ls220d\share` and `\\ls220d\timemachine` (or the DHCP name).
The Time Machine share advertises itself; the size cap is the `1100G` line
in `/srv/.nas-config/smb.conf`. Edit that file and restart `smbd`
(`/etc/init.d/S91smb restart`).

Set a webhook, if you want one, in `/srv/.nas-config/alert.conf`:

```
WEBHOOK_URL=https://example.invalid/nas
```

`nas-alert` POSTs a small JSON body. Leave the variable empty to log only.
Logs also go to `/srv/.nas-config/logs/alert.log` and `/run/nas/last-alert`.

## Update and rollback

There is no package manager. Bump Buildroot, Samba, or OpenSSL by editing
the defconfig (or moving to a newer Buildroot you have re-checked symbol by
symbol), rebuilding, and copying the three new files **and the build's
`SHA256SUMS`** to the NAS:

```sh
scp uImage.buffalo initrd.buffalo rootfs.ext2 SHA256SUMS root@ls220d:/srv/.nas-images/incoming/
ssh root@ls220d nas-update
ssh root@ls220d reboot
```

`nas-update` with no arguments (issues #2-#6, #18, #20). Each step must pass
before the next starts; nothing on the boot partitions changes until the new
root is written and verified:

1. **Preflight.** Both disks and both boot partitions present (`-b`), no
   update already pending, `SHA256SUMS` verified, both U-Boot headers sane
   (magic, header and data CRC, payload length, OS/arch/type/compression,
   load/entry address: the same checks as `check-images.sh`), the incoming initrd's `/UUID` equals the
   `rootfs.ext2` UUID and differs from the running root, and on every boot
   partition either `initrd.buffalo` or `initrd.buffalo.prev` points at the
   running root.
2. **Write the inactive root** (`sdb2` when `/` is `sda2`, and the reverse):
   first 4 MiB zeroed, the rest written, the first 4 MiB (superblock) written
   last. An interrupted write leaves a partition with no UUID that no initrd
   will pick; the boot files still point at the untouched running root.
3. **Verify it:** drop caches, `cmp -n` against the image, `fsck.ext4 -n -f`,
   UUID check.
4. **Record** `STATE=staging` in `nas-update.state` on both boot partitions,
   so `--rollback` is allowed if anything after this point fails or the power
   is cut (even when the previous generation was committed).
5. **Swap boot files** on `sdb1`, then `sda1` (U-Boot reads `sda1`): the
   running system's files become `*.prev` (only if they really point at the
   running root), the new files go to `*.new`, `sync`, `cmp`, then `mv` over
   the live names (atomic rename on ext3), `sync`, initrd first and kernel
   second. Each rename is atomic but the pair is not: a cut between them
   leaves a new initrd with the old kernel (plus an orphaned
   `uImage.buffalo.new`). That boots (the initrd carries no modules and the
   new root is already verified), but `--commit` refuses it, see below.
6. **Record** `STATE=staged` and a generation number in `nas-update.state` on
   both boot partitions (not on `/srv`, which can be degraded or read-only).

Reboot. The new initrd mounts the new root. When that boot is good:

```sh
nas-update --commit
```

`--commit` refuses unless you are running the staged image, every boot
partition's initrd points at the running root, **no `*.new` file is left on
any boot partition**, the boot partitions hold the same kernel, and that
kernel's SHA-256 is the `KSHA` recorded at staging (so a half-finished pair
swap cannot be blessed; fix it with `--rollback`, reboot, stage again). It copies the running root
onto the other disk (superblock last), verifies it with `cmp` after dropping
caches, checks the UUID, and records `STATE=committed`.

Rollback, **before** `--commit` (from the old system before rebooting, or
from the new one):

```sh
nas-update --rollback
reboot
```

`--rollback` refuses if the recorded generation is committed, or if the
recorded previous root UUID (which must match `initrd.buffalo.prev`) is not on
either root partition. A boot partition whose live initrd already points at
the previous root (a staging run cut before reaching it) is left alone. It
restores the kernel first and the initrd second (the reverse of staging), so
"initrd already previous" implies "kernel already previous", and removes
every leftover `*.new` on both boot partitions.
Otherwise it restores `*.prev` the same safe way and records
`STATE=rolledback`. An interrupted staging run (`STATE=staging`) can be rerun
from the old root; from the new root, `--commit` or `--rollback` first.

`nas-update --status` prints the running root, both roots' UUIDs, which root
each boot partition's initrd and `.prev` point at, and the state file.

After `--commit` the previous root is gone. Keep the previous build's files
off the NAS if you want a way back; stage them like a new update.

Last resort, if both boot partitions are unreadable: interrupt U-Boot and
use its TFTP boot, or Buffalo LSUpdater stock recovery. Do not depend on
NAND. The D model is not treated as having usable NAND; the SPI flash holds
U-Boot only, and this kernel is built without MTD, so nothing in the image
can read or write it.

## Console and lockout

The serial pads are not connected in a stock enclosure. `ttyS0` is still
the getty, at 115200, for a wired header. Root has no password, and `nas`
has no shell, so a serial login does not open a session.

The initrd waits about five seconds for Enter and then gives a rescue shell.
That is the break-glass path, and it needs the serial header. Build at least
one image with `board/authorized_keys` filled in, or seed
`/srv/.nas-config/ssh/authorized_keys` from the rescue environment before
the first boot.

## Known risks

- Pure GPT and the boot ext3 versus U-Boot 2011.12 are untested on this
  hardware (issues #9, #10). The spare-disk test is mandatory step one.
- Power switch trigger ships disabled (#15); watchdog daemon is opt-in
  (#16). Both need hardware measurement before they are turned on.
- The interrupted-update guarantees of `nas-update` were exercised in QEMU
  with simulated cuts, not with real power loss on SATA disks.
- Disk 0 is the only boot device U-Boot tries. RAID1 covers `/srv` and
  swap, not boot or root, until you physically swap disks or copy files.
- Duplicate root UUIDs are intentional after `--commit`. The initrd prefers
  `sda2`, then `sdb2`, and moves on if a candidate does not mount. Partial
  copies never carry a UUID (superblock written last).
- `poweroff` may reboot into U-Boot (`restart-poweroff`), not remove mains.
- Fan minimum is state 1 (~1850 rpm); it is never switched off.
- HDD LED mapping assumes `sda` is bay 1 and `sdb` is bay 2. A failed
  member (`sda4[0](F)` in `mdstat`) lights that bay's red LED (#23).
- `/srv` is mounted read-only (and `status.json` shows `srv_mode`/
  `srv_degraded`, power LED red) if `fsck -p` cannot repair it (#7). Only an
  md RAID1 device labelled `BRDATA` is used; swap only on md (#8).
- `smartd` uses `-n standby`, so a scheduled test does not spin a sleeping
  disk. Short test Sunday 02:00, long test on the 1st at 03:00.
- `mdadm --monitor --pid-file` and `thd --daemon --triggers --socket
  --pidfile` match the usual flags. They were not executed against the
  2025.08.1 binaries.
- The 60 MB figure is a budget. Measure RSS on the device
  (`ps` / `/proc/*/status`) before trusting it.
- NAND nodes exist in the DTS. This firmware does not use them.
- `nas-alert` and the status CGI are shell. A disk name with a quote in it
  would break the JSON. Normal `sdX` names are fine.

## Flash-safety plan

Nothing in this tree has touched real hardware. Treat every step below as a
gate: do not move to the next one until the previous one passed.

### Hard rules

- **Never write the SPI flash, U-Boot, or the U-Boot environment.** The
  image has no `fw_setenv`/`fw_printenv`, no `flashcp`, no `flash_erase`,
  and the kernel is built without MTD, so the flash is not even visible.
  The upstream `armada370_finish.sh` writes `/etc/fw_env.config` and the
  upstream post-image copies `armada370_nand_install.sh` onto the boot
  partition; this tree uses neither. `scripts/check-no-flash-writes.sh`
  (run by `post-build.sh`) fails the build if any of those tools or a
  `fw_env.config` end up in the target. U-Boot untouched means the unit can
  always be recovered from disk or TFTP.
- Everything this firmware changes lives on the **disks**. Worst case is
  "pull the disk, fix it on a PC", not a bricked board.

### Before touching the NAS

1. Back up whatever is on the current disks that you still want (for
   example Time Machine sparsebundles made while it ran Debian). The first
   install below wipes both disks.
2. Keep copies of the boot files that work today, off the NAS:
   - stock Buffalo firmware: `uImage.buffalo` and `initrd.buffalo` from the
     official LS200 firmware zip (see the Buffalo NAS wiki page "Extract
     Boot Files from Stock Firmware"), saved as
     `stock/uImage.buffalo.bak`, `stock/initrd.buffalo.bak`;
   - the current Debian boot files from its `/boot`, saved as
     `debian/uImage.buffalo.bak`, `debian/initrd.buffalo.bak`, plus a copy of
     `sgdisk --backup` of both disks and `mdadm --detail --scan`.
3. Have the Buffalo TFTP recovery files ready (below) and a PC that can be
   set to the recovery address.

### Staged test (no risk to the current disks)

0. **QEMU** (done on the build host, see *Review changes*): userspace boots,
   smbd/avahi/sshd start, idle RAM measured, `nas-update` ordering and
   interrupted writes simulated.
1. **MANDATORY FIRST HARDWARE STEP: spare disk, bay 1 only (issues #9,
   #10).** This is the only test of whether stock U-Boot reads a GPT disk
   and this ext3 at all. Power off, remove both production disks and label
   them by bay. Put a spare SATA disk (any size >= 4 GB) in bay 1.
   On a PC, partition it as in *Partition layout* (single disk: skip the
   mdadm steps or create degraded arrays with `missing`), make the boot ext3
   with the exact `mke2fs` line from *First install*, write `rootfs.ext2` to
   p2 and copy `uImage.buffalo` + `initrd.buffalo` to p1. Boot with the
   serial adapter attached if at all possible and watch U-Boot's
   `ext2load` load **both** files. If it fails: retry with a hybrid MBR on
   the same spare disk; if that fails too, stop. Record what worked in
   *Partition layout* before going further. Expected: power LED white, DHCP lease, SSH by key, `status.json`
   answers. If it does not come up within 5 minutes, power off, put the
   production disks back, and it boots as before (U-Boot was not touched).
   A USB-TTL serial adapter on the board's UART header (3.3 V, 115200 8N1)
   makes this step much easier to debug; strongly recommended.
2. **Spare disks, both bays.** Repeat with two spare disks and the full
   RAID1 layout. Pull one disk while running: LED and `status.json` must
   show degraded and `nas-alert` must fire. Re-add and watch the resync.
3. Exercise `nas-update`, `--rollback` and `--commit` on the spare disks,
   including pulling power during the root write and during the boot-file
   swap,
   including a deliberately broken kernel (e.g. truncated `uImage.buffalo`)
   to prove the pull-disk recovery path.
4. Capture the power-switch events and decide on `power.conf`; enable the
   watchdog daemon after several clean boots and one RAID resync.
5. Only then decide whether to move production disks to this firmware.

### Recovery paths, from least to most effort

1. **Rollback before commit:** `nas-update --rollback && reboot`.
2. **Bad kernel/initrd, box will not boot:** power off, pull disk 1 (bay 1),
   mount partition 1 on a Linux PC and rename `uImage.buffalo.prev` /
   `initrd.buffalo.prev` (or the `.bak` copies above) back into place.
3. **Back to Debian:** restore the Debian boot files and partition table
   from the backups taken above (or rerun the Debian_on_Buffalo installer).
4. **TFTP boot (U-Boot intact, disks blank or unbootable).** Per the
   Buffalo NAS wiki ("Restoring Stock Firmware via TFTP") and the
   Debian_on_Buffalo docs: set a PC's wired NIC to `192.168.11.1/24`
   (Buffalo's factory recovery address, not a LAN address), serve
   `uImage.buffalo` and `initrd.buffalo` from a TFTP server (stock files
   extracted from Buffalo's LS200 firmware zip, or the Debian_on_Buffalo
   installer files), cable the PC directly to the NAS, remove the drives,
   power on, wait for the red LED to blink 7 times, then press the function
   button. The NAS pulls both files and boots them; from the stock files,
   reinstall with LSUpdater in debug mode, from the Debian installer files,
   reinstall Debian. Test that the TFTP server answers before you need it.

## Review changes (IT, 2026-12-08)

The first draft came from Grok Build (headless, Grok CLI 1.0.97). IT built
it on Debian 13 x86_64 with Buildroot 2025.08.1, reviewed every file, and
changed the following:

| Change | Why |
| --- | --- |
| Kernel pinned to **6.12.121 LTS** (`BR2_LINUX_KERNEL_CUSTOM_VERSION`) with 6.12 headers | `LATEST` in Buildroot 2025.08.1 is 6.16.11, an EOL branch with no security fixes |
| `CONFIG_MTD` off (was MTD + SPI NOR on) | Nothing in the image may be able to touch the SPI flash holding U-Boot and its env |
| `scripts/check-no-flash-writes.sh`, run from `post-build.sh` | Fails the build if `fw_setenv`, `flashcp`, `flash_erase`, `nandwrite`, UBI tools, `fw_env.config` or `/dev/mtd` references reach the rootfs |
| BusyBox fragment explicitly disables flash/UBI applets | Belt and braces for the same rule |
| `post-image.sh` calls `bootfs_prep` | Build failed: upstream creates the boot staging dir in `common_finish`, which this tree skips |
| Root shadow entry `*` instead of `!` | **Found in QEMU:** OpenSSH (no PAM) treats `!` as a locked account and refused even key logins — the box would have been unreachable |
| `nas-boot` creates `/var/empty` | `/var` is tmpfs; sshd needs its privilege-separation dir |
| `haveged` removed | Kernel jitter entropy makes `getrandom()` ready early on 6.x; saves a daemon |
| Fan never stopped (minimum state 1) | Fan off below 33 °C was unsafe: no SoC-temperature feedback loop |
| BusyBox `watchdog -F` | Without `-F` it forks and the init script's pidfile points at a dead parent |
| Dropped `S01syslogd`/`S02klogd`/`S50crond` | inittab already respawns syslogd/klogd; no crontabs |
| `sshd_config`: removed `ChallengeResponseAuthentication` and `UsePAM` | Deprecated/unsupported keywords in OpenSSH 10.0 without PAM |

### Build result

- Buildroot 2025.08.1, GCC 14.3.0, glibc 2.41, Linux 6.12.121 (`-armada370`),
  Samba 4.22.4, OpenSSH 10.0p1, OpenSSL 3.5.4, GnuTLS 3.8.10, avahi 0.8,
  mdadm 4.3, smartmontools 7.5, BusyBox 1.37.0, curl 8.16.0.
- `uImage.buffalo` 3.36 MB (shim + zImage 3.2 MB + LS220D DTB),
  `initrd.buffalo` 2.08 MB, `rootfs.ext2` 256 MiB image with ~65 MB used.

## Review changes, round 2 (IT, 2026-12-08, branch `review-fixes`)

Inputs: a free ChatGPT review and a Claude review (Bill ran it), both of
`e6db81f`. IT checked every finding against the files; the valid ones are
issues #2-#24. Fixes:

| Issue | Change |
| --- | --- |
| #2, #3, #4, #18, #20 | `nas-update` rewritten: `set -eu`, lock, preflight (both disks `-b`, nothing pending, `SHA256SUMS`, header magic/length, initrd `/UUID` == rootfs UUID), root written superblock-last and verified (`cmp -n` after `drop_caches`, `fsck -n -f`, UUID) **before** any boot file changes; boot files swapped via `*.new` + `cmp` + rename; `.prev` refreshed only from files that boot the running root |
| #5, #6 | `--commit` requires the staged image to be running and all boot files to point at it; copy superblock-last + `cmp`; `--rollback` refused when the recorded generation is committed or the `.prev` root UUID is on no disk. State lives on the boot partitions |
| #7, #8 | `nas-boot`: `/srv` rw only if `fsck -p` exits < 4, else read-only + `/run/nas/srv-degraded` + alert (shown in `status.json`, power LED red); `/srv` only from an md RAID1; swap only on md |
| #21 | `/boot` mounted read-only from sda1/sdb1 by label; `nas-update` remounts rw only while writing. Also: `/boot` did not exist in the read-only image, so it was never mounted at all (found by the QEMU update test); post-build now creates it |
| #19 | Own initrd `/init` (`board/initrd-init`): per-candidate mount + `/sbin/init` check, sda2 then sdb2, fallback to any root, rescue shell instead of kernel panic |
| #11, #12, #13 | `scripts/check-kernel-config.sh`, `scripts/check-images.sh`; `post-image.sh` `set -eu` with explicit output checks |
| #14 | Guard scans the whole target and initrd trees and BusyBox applets; kernel `CONFIG_DEVMEM` and `CONFIG_SPI_ORION` off (with `/dev/mem` root could drive the SPI controller), BusyBox `devmem` off |
| #15, #16 | Power-switch trigger disabled (`power.conf.disabled`; the old `power` file was never loaded by triggerhappy); watchdog daemon opt-in; both documented |
| #9, #10, #17 | Mandatory spare-disk U-Boot test as step one; `mke2fs -b 4096 -I 128`; serial-number checks before `sgdisk --zap-all` |
| #22, #23 | Fan reads SMART 194 then 190, ignores non-fatal `smartctl` exit bits, forces state 2 for an awake disk with no reading; failed md member `sdX4[n](F)` lights its bay LED |
| #24 | Upstream pinned to 9ce7481 (`scripts/check-upstream-pin.sh`, plus SHA256 of `functions.sh` and `armhf_shim`) |
| Gemini round (PR #25): #26 | initrd retries the UUID match while the disks appear and only falls back to "any root" after both partitions exist or 8 s after the first (20 s max); a slow second disk no longer boots the old root |
| #27 | Kernel-config guard also asserts RD_GZIP, TMPFS, BINFMT_ELF/SCRIPT, SERIAL_8250 + _CONSOLE + **_DW** (the real Armada 370 UART driver) + OF_PLATFORM, THERMAL_HWMON; MODULES, DEVKMEM, DEVPORT, KEXEC(_FILE) off (MODULES, DEVPORT and KEXEC are now off in the kernel fragment; UDF and the OMAP RNG are dropped). `EXT3_FS` deliberately not asserted (6.12 stub) |
| #28 | `--commit` refuses on any `*.new`, differing kernels, or a kernel that is not the recorded `KSHA` |
| #29 | `--rollback` removes `*.new` on both boot partitions; restores uImage before initrd |
| #30 | `nas-update` checks the full U-Boot header: both CRCs, OS, arch, type, compression, load/entry |
| #31 | Flash guard scans every file (ELF too) for MTD/flash-tool strings, `/dev/mem` only in `lscpu`/`mdadm`/`mdmon`, any BusyBox binary for applets (UBI list completed), and fails on shipped `.ko` |
| #32 | initrd no longer falls back to `blkid -U`; only `sda2`/`sdb2` are ever considered |
| (IT, own diff review) | `STATE=staging` recorded after the new root verifies and before the boot-file swap. Without it, a cut or rename failure between the two boot partitions after a committed generation left `STATE=committed`, and `--rollback` refused although `.prev` was valid. `--rollback` now skips a boot partition whose live initrd already points at the previous root |
| (IT) | `/etc/e2fsck.conf` `broken_system_clock = true`: no RTC, so before NTP every superblock time is "in the future" and `nas-update`'s `fsck -n` would refuse a good image |

### QEMU update test (`test/qemu/update_test.py`)

Two virtio-scsi disks show up as `sda`/`sdb`, partitioned like the real
install (smaller). Every boot loads `initrd.buffalo` **from sda1 of the disk
image**, as U-Boot would. Power cuts are QEMU being killed mid-operation.
Output of the last run (35/35 passed): `test/qemu/results/update-test.txt`.

Cases: mismatched initrd/rootfs refused before any write; power cut during
the root write (old root boots, new partition has no UUID); rerun completes
with the clock at 1970; second update while pending refused; `--commit`
before booting the new image refused; rollback before commit; power cut
during `--commit` (initrd fails over to the other disk); `--rollback` after
commit refused; power cut between the two boot partitions after a committed
generation, then `--rollback`; a same-UUID copy without `/sbin/init`
skipped; no usable root gives the rescue shell, not a panic; `nas-update`
with one disk refused, nothing written to `/dev`.

Gemini round additions: a second disk that appears 7 s into the initrd's wait
(sdb hot-plugged; sda2 holds the old root) must still boot the staged root
(`test/qemu/results/slow-disk-with-old-initrd-FAILS.txt` is the same case run
against the previous initrd: it boots the old root, so the test does bite);
a valid `SHA256SUMS` over a uImage with one flipped payload byte is refused
(data CRC); `--commit` is refused with an orphaned `uImage.buffalo.new`
(the state a cut between the two renames leaves), with different kernels on
the two boot partitions, and with the same old kernel on both but a new
initrd (recorded `KSHA`); `--rollback` removes an orphaned `*.new`; then
`--commit` after rollback still works. The cut between the two renames is
reproduced by writing that on-disk state, not by timing a kill.

### QEMU userspace test (`test/qemu/run_test.py`)

The Armada 370 kernel cannot run in QEMU, so the test boots the **real
rootfs and the real project initrd** on an armv7 `virt` machine with a
6.12.121 `multi_v7` kernel (virtio disks/net). Test-only edits are made to a
copy of the image (a console shell and a throwaway SSH key).

- Project initrd finds the root by UUID, mounts it read-only, `switch_root`s.
- `nas-boot` assembles the RAID1 (metadata 1.2), mounts `/srv`, seeds
  `/srv/.nas-config`, generates host keys, bind-mounts config.
- Samba 4.22.4 `vfs_fruit` loaded; `testparm` shows `server min protocol =
  SMB3_00` and the Time Machine options; SMB3 list/mkdir works; an SMB2-only
  client is refused (`NT_STATUS_NOT_SUPPORTED`).
- avahi: `Service "ls220d" (/etc/avahi/services/nas.service) successfully
  established`.
- sshd: key login works; password/keyboard-interactive refused
  (`sshd -T`: passwordauthentication no, authenticationmethods publickey).
- Failing one RAID member: `nas-alert` fired from `mdadm --monitor`,
  `status.json` reported `degraded` and the alert text.
- **Idle RAM: ~22.4 MB used** (round-2 build; was 22.9 MB) (`free`, excluding 37 MB page cache) of
  232 MB, all services up after 2 minutes idle. `smbd` ~11 MB RSS + two
  ~4.5 MB helpers. Kernel-side numbers on the real board will differ a bit.

Not covered by QEMU (needs hardware or serial): U-Boot loading the uImage,
U-Boot reading GPT and the boot ext3, the armhf shim and appended DTB,
SATA/mvneta drivers, fan/LED/switch GPIOs and switch polarity, `orion_wdt`
and any U-Boot-armed watchdog, real SMART data, real power loss on SATA
disks. (The QEMU test kernel is multi_v7 with MTD, so `/dev/mtd0` appears
there; the image kernel has no MTD.)
