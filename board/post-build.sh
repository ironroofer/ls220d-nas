#!/bin/bash
# Runs inside the Buildroot fakeroot, after the overlay is copied.
# Does not call scripts/common_finish and does not read ~/buildroot_keep.

set -e

board=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
keys="$board/authorized_keys"

# Root has no password login. SSH uses the authorized_keys file only.
if [ -f "$TARGET_DIR/etc/shadow" ]; then
	# IT fix: '*' (no usable password), NOT '!'. OpenSSH without PAM treats
	# a '!' hash as a locked account and refuses even public-key logins
	# (found in the QEMU test: "User root not allowed because account is locked").
	sed -i 's|^root:[^:]*:|root:*:|' "$TARGET_DIR/etc/shadow"
fi
if [ -f "$TARGET_DIR/etc/passwd" ]; then
	sed -i 's|^root:\([^:]*\):|root:x:|' "$TARGET_DIR/etc/passwd"
fi

mkdir -p "$TARGET_DIR/etc/ssh" "$TARGET_DIR/root/.ssh"
chmod 700 "$TARGET_DIR/root/.ssh" "$TARGET_DIR/etc/ssh"

# Bind-mount points. Empty on purpose; nas-boot covers them with real keys.
for f in ssh_host_ed25519_key ssh_host_ed25519_key.pub \
	ssh_host_rsa_key ssh_host_rsa_key.pub authorized_keys
do
	[ -e "$TARGET_DIR/etc/ssh/$f" ] || : > "$TARGET_DIR/etc/ssh/$f"
done

if [ -s "$keys" ]; then
	install -m 600 "$keys" "$TARGET_DIR/etc/ssh/authorized_keys"
	install -m 600 "$keys" "$TARGET_DIR/root/.ssh/authorized_keys"
else
	echo "ls220d-nas: board/authorized_keys is missing or empty." >&2
	echo "ls220d-nas: SSH will reject everyone until a key is installed." >&2
	chmod 600 "$TARGET_DIR/etc/ssh/authorized_keys"
fi

# Drop host keys if a previous package step generated any. They are
# created on the device and stored under /srv/.nas-config/ssh/.
find "$TARGET_DIR/etc/ssh" -name 'ssh_host_*' -type f -size +0c -exec truncate -s 0 {} \;

chmod 755 \
	"$TARGET_DIR/usr/sbin/nas-boot" \
	"$TARGET_DIR/usr/sbin/nas-update" \
	"$TARGET_DIR/usr/sbin/nas-httpd" \
	"$TARGET_DIR/usr/sbin/nas-ntp" \
	"$TARGET_DIR/usr/sbin/nas-housekeeping" \
	"$TARGET_DIR/usr/libexec/nas-alert" \
	"$TARGET_DIR/usr/share/nas/www/status.json" \
	"$TARGET_DIR"/etc/init.d/S*

# /boot must exist in the image: root is read-only, so nas-boot cannot
# create the mount point at runtime (found in the QEMU update test, #21).
mkdir -p "$TARGET_DIR/var/lib/samba/private" "$TARGET_DIR/var/log/samba" \
	"$TARGET_DIR/run/samba" "$TARGET_DIR/srv" "$TARGET_DIR/boot"
chmod 700 "$TARGET_DIR/var/lib/samba" "$TARGET_DIR/var/lib/samba/private"

# IT: BusyBox init's package scripts would start a second syslogd/klogd;
# inittab already respawns both.
rm -f "$TARGET_DIR/etc/init.d/S01syslogd" "$TARGET_DIR/etc/init.d/S02klogd" \
	"$TARGET_DIR/etc/init.d/S50crond"  # no crontabs; saves a daemon

# IT: brick-safety guard. Nothing may be able to write SPI/MTD/U-Boot env.
# Scans the whole target tree and asserts the FINAL kernel .config (issues
# #11, #14). The initrd tree is scanned again in post-image.sh.
set -- "$BUILD_DIR"/linux-[0-9]*/.config
[ "$#" -eq 1 ] && [ -f "$1" ] || { echo "ls220d-nas: expected exactly one linux-*/.config in $BUILD_DIR" >&2; exit 1; }
"$board/../scripts/check-no-flash-writes.sh" "$TARGET_DIR" "$1"

exit 0
