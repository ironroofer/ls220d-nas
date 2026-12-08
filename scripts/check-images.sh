#!/bin/sh
# Post-image acceptance checks (issues #11/#12). Fails the build if:
#   - a U-Boot legacy header is malformed (magic, header CRC, data size,
#     data CRC), or has the wrong type / load / entry address;
#   - the root UUID baked into initrd.buffalo (/UUID) is not the UUID of
#     rootfs.ext2;
#   - the initrd's /init is not this project's board/initrd-init.
# Usage: check-images.sh <BINARIES_DIR> <mkimage> <initrd-init>
set -eu
b=${1:?BINARIES_DIR}
mk=${2:?mkimage}
init=${3:?initrd-init}
PY=$(command -v python3 || echo "${HOST_DIR:-}/bin/python3")
bad=0
fail() { echo "check-images: $*" >&2; bad=1; }

hdr() {  # file type load entry comp
	"$PY" - "$@" <<'PYEOF' || return 1
import struct, sys, zlib
f, typ, load, entry, comp = sys.argv[1], int(sys.argv[2]), int(sys.argv[3], 16), int(sys.argv[4], 16), int(sys.argv[5])
d = open(f, 'rb').read()
if len(d) < 64: sys.exit(f"{f}: shorter than a header")
(magic, hcrc, _t, size, ld, ep, dcrc, _os, arch, ty, cp) = struct.unpack('>IIIIIIIBBBB', d[:32])
h = bytearray(d[:64]); h[4:8] = b'\0\0\0\0'
errs = []
if magic != 0x27051956: errs.append('bad magic')
if zlib.crc32(bytes(h)) & 0xffffffff != hcrc: errs.append('header CRC mismatch')
if size != len(d) - 64: errs.append(f'data size {size} != file payload {len(d)-64}')
if zlib.crc32(d[64:64+size]) & 0xffffffff != dcrc: errs.append('data CRC mismatch')
if arch != 2: errs.append(f'arch {arch} != ARM(2)')
if ty != typ: errs.append(f'type {ty} != {typ}')
if cp != comp: errs.append(f'compression {cp} != {comp}')
if ld != load or ep != entry: errs.append(f'load/entry {ld:#x}/{ep:#x} != {load:#x}/{entry:#x}')
if errs: sys.exit(f"{f}: " + '; '.join(errs))
PYEOF
}

# kernel: IH_TYPE_KERNEL=2, no compression (0), 0x8000; ramdisk: type 3, gzip (1), 0
hdr "$b/uImage.buffalo" 2 0x00008000 0x00008000 0 || fail "uImage.buffalo header"
hdr "$b/initrd.buffalo" 3 0x0 0x0 1 || fail "initrd.buffalo header"
"$mk" -l "$b/uImage.buffalo" >/dev/null || fail "mkimage -l uImage.buffalo"
"$mk" -l "$b/initrd.buffalo" >/dev/null || fail "mkimage -l initrd.buffalo"

root_uuid=$(blkid -p -o value -s UUID "$b/rootfs.ext2" 2>/dev/null || /sbin/blkid -p -o value -s UUID "$b/rootfs.ext2")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
tail -c +65 "$b/initrd.buffalo" | gzip -dc > "$tmp/initrd.cpio" || fail "initrd payload is not gzip"
( cd "$tmp" && cpio -id --quiet UUID init bin/blkid < initrd.cpio ) || fail "cannot unpack initrd"
init_uuid=$(cat "$tmp/UUID" 2>/dev/null || true)
[ -n "$root_uuid" ] || fail "rootfs.ext2 has no UUID"
[ "$init_uuid" = "$root_uuid" ] || fail "initrd /UUID ($init_uuid) != rootfs.ext2 UUID ($root_uuid)"
cmp -s "$tmp/init" "$init" || fail "initrd /init is not board/initrd-init"
[ -s "$tmp/bin/blkid" ] || fail "initrd has no util-linux blkid"

[ "$bad" = 0 ] && echo "check-images: OK (root UUID $root_uuid, headers and CRCs valid)"
exit $bad
