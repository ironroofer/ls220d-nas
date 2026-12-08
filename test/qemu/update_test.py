#!/usr/bin/env python3
"""QEMU test of nas-update ordering, interrupted writes, commit/rollback
guards and the project initrd's root selection.

Two virtio-scsi disks appear as sda/sdb, partitioned like the real install
(smaller sizes). Each boot loads initrd.buffalo FROM sda1 of the disk image,
as U-Boot would. The kernel is the QEMU test kernel (multi_v7 + virtio-scsi),
not the Armada 370 kernel. "Power cuts" are QEMU being killed (Ctrl-A x),
which drops everything not yet written to the image file.

usage: update_test.py <output/images dir> <workdir with zImage, inittab.test>
"""
import os, re, shutil, socket, subprocess, sys, time, pexpect

IMG, W = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
os.environ["PATH"] += ":/usr/sbin:/sbin"
MKIMAGE = os.path.join(IMG, "..", "host", "bin", "mkimage")
K = os.path.join(W, "zImage")
T = os.path.join(W, "update"); os.makedirs(T, exist_ok=True)
LOG = open(os.path.join(T, "console.log"), "w")
MiB = 1 << 20
P1, P2, P3, P4 = (1, 64), (65, 300), (365, 32), (397, 700)   # (start MiB, size MiB)
DISK_MIB = 1100
RESULTS = []

def sh(c, check=True):
    r = subprocess.run(c, shell=True, capture_output=True, text=True)
    if check and r.returncode:
        raise SystemExit(f"host cmd failed: {c}\n{r.stdout}{r.stderr}")
    return r.stdout.strip()

def result(name, ok, detail=""):
    RESULTS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}", flush=True)

def t(p): return os.path.join(T, p)

# ------------------------------------------------------------ host setup
def make_root(name, ver, uuid=None):
    shutil.copy(os.path.join(IMG, "rootfs.ext2"), t(name))
    with open(t("ver"), "w") as f: f.write(ver + "\n")
    for src, dst in ((os.path.join(W, "inittab.test"), "/etc/inittab"), (t("ver"), "/etc/nas-test-version")):
        sh(f"debugfs -w -R 'rm {dst}' {t(name)}", check=False)
        sh(f"debugfs -w -R 'write {src} {dst}' {t(name)}")
    if uuid:
        sh(f"e2fsck -fy {t(name)}", check=False)
        sh(f"tune2fs -U {uuid} {t(name)}")
    return sh(f"blkid -p -o value -s UUID {t(name)}")

def make_initrd(uuid, out):
    d = t("initrd.d"); shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
    sh(f"cd {d} && gzip -dc {IMG}/initrd.gz | cpio -id --quiet")
    open(os.path.join(d, "UUID"), "w").write(uuid + "\n")
    sh(f"cd {d} && find . | cpio -o -H newc --quiet | gzip -n > {t('x.gz')}")
    sh(f"{MKIMAGE} -A arm -O linux -T ramdisk -C gzip -a 0 -e 0 -n buildroot-initrd -d {t('x.gz')} {out} >/dev/null")

def bootfs(files, out):
    sh(f"rm -f {out}; truncate -s {P1[1]}M {out}")
    sh(f"mke2fs -q -t ext3 -L BRBOOT -b 4096 -I 128 -O none,has_journal,filetype,sparse_super {out}")
    for f in files:
        sh(f"debugfs -w -R 'write {f} {os.path.basename(f)}' {out}")

def make_disk(path, root, boot):
    sh(f"rm -f {path}; truncate -s {DISK_MIB}M {path}")
    sh(f"sgdisk -a 2048 -n 1:{P1[0]*2048}:+{P1[1]}M -t 1:8300 -c 1:BRBOOT "
       f"-n 2:{P2[0]*2048}:+{P2[1]}M -t 2:8300 -c 2:BRROOT "
       f"-n 3:{P3[0]*2048}:+{P3[1]}M -t 3:FD00 -c 3:BRSWAP "
       f"-n 4:{P4[0]*2048}:+{P4[1]}M -t 4:FD00 -c 4:BRDATA {path} >/dev/null")
    sh(f"dd if={boot} of={path} bs=1M seek={P1[0]} conv=notrunc status=none")
    sh(f"dd if={root} of={path} bs=1M seek={P2[0]} conv=notrunc status=none")

def sda1_initrd():
    """What U-Boot would load: initrd.buffalo from sda1, header stripped."""
    sh(f"dd if={t('sda.img')} of={t('p1.img')} bs=1M skip={P1[0]} count={P1[1]} status=none")
    sh(f"rm -f {t('cur.buffalo')}; debugfs -R 'dump initrd.buffalo {t('cur.buffalo')}' {t('p1.img')}")
    sh(f"tail -c +65 {t('cur.buffalo')} > {t('cur.gz')}")
    d = t("cur.d"); shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
    sh(f"cd {d} && gzip -dc {t('cur.gz')} | cpio -id --quiet UUID")
    return open(os.path.join(d, "UUID")).read().strip()

def p2_uuid(disk):
    sh(f"dd if={t(disk)} of={t('p2.img')} bs=1M skip={P2[0]} count={P2[1]} status=none")
    return sh(f"blkid -p -o value -s UUID {t('p2.img')}", check=False)

uA = make_root("A.ext2", "A")
uB = make_root("B.ext2", "B", uuid=sh("uuidgen"))
uC = make_root("C.ext2", "C", uuid=sh("uuidgen"))
shutil.copy(os.path.join(IMG, "initrd.buffalo"), t("A.initrd"))        # the real build's initrd
make_initrd(uB, t("B.initrd"))
make_initrd(uC, t("C.initrd"))
shutil.copy(os.path.join(IMG, "uImage.buffalo"), t("uImage.buffalo"))
# Distinct but valid kernels for the later generations (same payload, new
# header name): a half-finished swap must be visible as a different kernel.
sh(f"tail -c +65 {t('uImage.buffalo')} > {t('k.bin')}")
for n in ("2", "3"):
    sh(f"{MKIMAGE} -A arm -O linux -T kernel -C none -a 0x8000 -e 0x8000 -n gen{n}-kernel -d {t('k.bin')} {t('uImage'+n+'.buffalo')} >/dev/null")
# valid header and SHA256SUMS, one payload byte flipped: only the CRC can tell
d = bytearray(open(t("uImage2.buffalo"), "rb").read()); d[1000] ^= 0xff
open(t("uImage-badcrc.buffalo"), "wb").write(d)
print(f"A={uA} B={uB} C={uC}")

# transfer disk: B set + SHA256SUMS, and a mismatched set (A's initrd with B's root)
x = t("xfer"); shutil.rmtree(x, ignore_errors=True)
open(t("tiny.ext2"), "wb").write(os.urandom(1 << 20))
for d, ini, root, ker in (("B", "B.initrd", "B.ext2", "uImage2.buffalo"), ("bad", "A.initrd", "B.ext2", "uImage2.buffalo"),
                          ("C", "C.initrd", "C.ext2", "uImage3.buffalo"), ("badcrc", "B.initrd", "tiny.ext2", "uImage-badcrc.buffalo")):
    os.makedirs(f"{x}/{d}")
    shutil.copy(t(ker), f"{x}/{d}/uImage.buffalo")
    shutil.copy(t(ini), f"{x}/{d}/initrd.buffalo")
    shutil.copy(t(root), f"{x}/{d}/rootfs.ext2")
    sh(f"cd {x}/{d} && sha256sum uImage.buffalo initrd.buffalo rootfs.ext2 > SHA256SUMS")
sh(f"rm -f {t('xfer.img')}; truncate -s 1100M {t('xfer.img')}; mke2fs -q -t ext4 -d {x} {t('xfer.img')}")

shutil.copy(t("A.initrd"), t("initrd.buffalo"))
bootfs([t("uImage.buffalo"), t("initrd.buffalo")], t("bootA.img"))
shutil.copy(t("bootA.img"), t("bootA2.img"))
make_disk(t("sda.img"), t("A.ext2"), t("bootA.img"))
make_disk(t("sdb.img"), t("A.ext2"), t("bootA2.img"))

# ------------------------------------------------------------ guest helpers
N = [0]
BOOT_PRE = ""
def hotplug(sock, cmd):
    s_ = socket.socket(socket.AF_UNIX); s_.connect(sock); s_.settimeout(10)
    try: s_.recv(4096)
    except Exception: pass
    s_.sendall((cmd + "\n").encode()); time.sleep(1)
    try: s_.recv(4096)
    except Exception: pass
    s_.close()

def boot(disks=("sda.img", "sdb.img"), slow_sdb=None):
    """slow_sdb=N: the second disk is not there at boot; hot-plugged N s after the
    initrd's 'Press ENTER' line (the retry window is open by then)."""
    want = sda1_initrd()
    mon = t("mon.sock")
    if os.path.exists(mon): os.remove(mon)
    cmd = (f"qemu-system-arm -M virt -cpu cortex-a15 -m 256 -nographic -no-reboot -nic none "
           f"-kernel {K} -initrd {t('cur.gz')} -append 'console=ttyAMA0' "
           f"-device virtio-scsi-device,id=scsi ")
    for i, d in enumerate(disks):
        cmd += f"-drive if=none,file={t(d)},format=raw,id=d{i},cache=writeback "
        if not (slow_sdb and i == 1):
            cmd += f"-device scsi-hd,drive=d{i},bus=scsi.0,channel=0,scsi-id={i},lun=0 "
    if slow_sdb: cmd += f"-monitor unix:{mon},server,nowait "
    cmd += f"-drive if=none,file={t('xfer.img')},format=raw,id=x,readonly=on -device virtio-blk-device,drive=x"
    p = pexpect.spawn(cmd, encoding="utf-8", timeout=600, logfile=LOG)
    if slow_sdb:
        p.expect("initrd: Press ENTER", timeout=300)
        time.sleep(slow_sdb)
        hotplug(mon, "device_add scsi-hd,drive=d1,bus=scsi.0,channel=0,scsi-id=1,lun=0,id=hp1")
    i = p.expect([r"initrd: root is (/dev/\S+) \(UUID (\S+)\)", r"initrd: rescue shell:"], timeout=300)
    if i == 1:
        return p, None, None, want
    dev, uuid = p.match.group(1), p.match.group(2)
    global BOOT_PRE
    BOOT_PRE = p.before
    p.expect("please press Enter|# ", timeout=300)
    time.sleep(45); p.sendline("")
    return p, dev, uuid, want

def run(p, c, t_=600):
    N[0] += 1; m = f"__E{N[0]}__"
    p.sendline(f'{c}; echo "__R$?__""__E{N[0]}__"')
    p.expect(r"__R(\d+)__" + m + r"\r*\n", timeout=t_)
    return int(p.match.group(1)), p.before

def cut(p):
    """Power cut: kill QEMU now; nothing unflushed reaches the disk image."""
    p.send("\x01x")
    try: p.expect(pexpect.EOF, timeout=30)
    except Exception: p.terminate(force=True)

def off(p):
    p.sendline("sync; poweroff -f")
    try: p.expect(pexpect.EOF, timeout=120)
    except Exception: p.terminate(force=True)

def ver(p):
    return run(p, "cat /etc/nas-test-version")[1].strip().splitlines()[-1]

STAGE = "cp /tmp/x/B/* /srv/.nas-images/incoming/ && nas-update"

# ------------------------------------------------------------ scenario
# Boot 1: original install, both roots = A. Create the RAID1 data array.
p, dev, uuid, want = boot()
result("boot1 initrd picks sda2 with the initrd's UUID", dev == "/dev/sda2" and uuid == uA == want, f"{dev} {uuid}")
run(p, "mdadm --create /dev/md1 --run --level=1 --raid-devices=2 --metadata=1.2 /dev/sda4 /dev/sdb4 && mkfs.ext4 -q -L BRDATA /dev/md1")
run(p, "mdadm --create /dev/md0 --run --level=1 --raid-devices=2 --metadata=1.2 /dev/sda3 /dev/sdb3 && mkswap -L BRSWAP /dev/md0")
off(p)

# Boot 2: nas-boot mounts /srv from md; /boot is ro. Bad set refused. Then a
# real nas-update interrupted by a power cut during the root write.
p, dev, uuid, want = boot()
rc, o = run(p, "awk '$2==\"/srv\"||$2==\"/boot\"{print $1,$2,$4}' /proc/mounts")
result("nas-boot: /srv on md (rw), /boot read-only", "/dev/md1 /srv rw" in o and re.search(r"/dev/sda1 /boot ro", o) is not None, o.strip().replace("\n", " | "))
run(p, "mkdir -p /tmp/x && mount -o ro /dev/vda /tmp/x && ls /x")
rc, o = run(p, "mkdir -p /srv/.nas-images/incoming && cp /tmp/x/bad/* /srv/.nas-images/incoming/ && nas-update")
result("mismatched initrd/rootfs set refused before any write", rc != 0 and "different builds" in o, o.strip().splitlines()[-1] if o.strip() else "")
rc, o = run(p, "cp /tmp/x/badcrc/* /srv/.nas-images/incoming/ && nas-update")
result("valid SHA256SUMS but corrupt uImage payload refused (data CRC)", rc != 0 and "data CRC mismatch" in o, o.strip().splitlines()[-1] if o.strip() else "")
rc, o = run(p, "nas-update --status")
print(o)
p.sendline(STAGE)
p.expect("writing root image to /dev/sdb2", timeout=120)
time.sleep(3)      # mid-write
cut(p)
result("power cut during root write: sda1 still holds the old initrd", sda1_initrd() == uA)
result("power cut during root write: sdb2 carries no UUID (superblock not yet written)", p2_uuid("sdb.img") in ("", None), repr(p2_uuid("sdb.img")))

# Boot 3: old root boots. Rerun nas-update to completion; pending guards.
p, dev, uuid, want = boot()
result("after interrupted write the old root boots", dev == "/dev/sda2" and uuid == uA and ver(p) == "A", f"{dev} {uuid}")
run(p, "mkdir -p /tmp/x && mount -o ro /dev/vda /tmp/x")
run(p, "date -s '1970-01-02 00:00:00'")   # no RTC on the LS220D: clock at the epoch before NTP
rc, o = run(p, STAGE)
result("nas-update completes with the clock at 1970 (write, verify, swap)", rc == 0 and "staged generation" in o, o.strip().splitlines()[-1])
rc, o = run(p, "nas-update")
result("second nas-update while pending refused (.prev protected)", rc != 0 and "pending" in o)
rc, o = run(p, "nas-update --commit")
result("--commit before booting the staged image refused", rc != 0 and "not running the staged image" in o)
rc, o = run(p, "nas-update --status"); print(o)
off(p)
result("sda1 initrd now points at B", sda1_initrd() == uB)

# Boot 4: new root, with sdb appearing 2 s into the initrd's retry window
# (sda2 is the old root A, the initrd wants B). The old loop left as soon as
# sda2 existed and booted A with B's initrd.
p, dev, uuid, want = boot(slow_sdb=7)
result("slow second disk: initrd waits and boots the staged root from sdb2", dev == "/dev/sdb2" and uuid == uB and ver(p) == "B", f"{dev} {uuid}")
result("slow second disk: no 'does not match this initrd' fallback", "does not match this initrd" not in BOOT_PRE and "no usable root" not in BOOT_PRE)
if os.environ.get("UPDATE_TEST_STOP") == "slowdisk":
    off(p); print("stopped after the slow-disk case"); print(f"{sum(1 for r in RESULTS if r[1])}/{len(RESULTS)} passed"); sys.exit(0 if all(r[1] for r in RESULTS) else 1)
rc, o = run(p, "nas-update --rollback")
result("--rollback before commit accepted", rc == 0, o.strip().splitlines()[-1])
off(p)
p, dev, uuid, want = boot()
result("after rollback the old root boots", dev == "/dev/sda2" and uuid == uA and ver(p) == "A", f"{dev} {uuid}")
# Stage again, boot B, commit with a power cut in the middle.
run(p, "mkdir -p /tmp/x && mount -o ro /dev/vda /tmp/x")
rc, o = run(p, "nas-update")   # same files still in incoming
result("restage after rollback", rc == 0, o.strip().splitlines()[-1])
off(p)
p, dev, uuid, want = boot()
result("restaged image boots", dev == "/dev/sdb2" and uuid == uB)
# Reproduce what a power cut between the two renames leaves on sda1: new
# initrd, OLD kernel, orphaned uImage.buffalo.new. --commit must refuse and
# must not touch sda2.
run(p, "mount -o remount,rw /boot && cp /boot/uImage.buffalo /tmp/k.new && cp /tmp/k.new /boot/uImage.buffalo.new && cp /boot/uImage.buffalo.prev /boot/uImage.buffalo && sync")
rc, o = run(p, "nas-update --commit")
rc2, o2 = run(p, "blkid -p -o value -s UUID /dev/sda2")
result("--commit refused with an orphaned *.new from an interrupted pair swap", rc != 0 and "left over" in o and o2.strip().splitlines()[-1] == uA, o.strip().splitlines()[-1] if o.strip() else "")
run(p, "rm /boot/uImage.buffalo.new && sync")
rc, o = run(p, "nas-update --commit")
rc2, o2 = run(p, "blkid -p -o value -s UUID /dev/sda2")
result("--commit refused when the two boot partitions hold different kernels", rc != 0 and "different kernels" in o and o2.strip().splitlines()[-1] == uA, o.strip().splitlines()[-1] if o.strip() else "")
# both partitions on the old kernel but the initrd already new: only the recorded hash can tell
run(p, "mkdir -p /tmp/m && mount -t ext3 /dev/sdb1 /tmp/m && cp /tmp/m/uImage.buffalo.prev /tmp/m/uImage.buffalo && sync")
rc, o = run(p, "nas-update --commit")
rc2, o2 = run(p, "blkid -p -o value -s UUID /dev/sda2")
result("--commit refused when the kernel is not the recorded one (new initrd, old kernel on both)", rc != 0 and "recorded kernel" in o and o2.strip().splitlines()[-1] == uA, o.strip().splitlines()[-1] if o.strip() else "")
run(p, "cp /tmp/k.new /boot/uImage.buffalo && cp /tmp/k.new /tmp/m/uImage.buffalo && sync && umount /tmp/m && mount -o remount,ro /boot")   # swap completed by hand
p.sendline("nas-update --commit")
p.expect("copying /dev/sdb2 onto /dev/sda2", timeout=120)
time.sleep(3)
cut(p)
result("power cut during commit copy: sda2 carries no UUID", p2_uuid("sda.img") in ("", None), repr(p2_uuid("sda.img")))

# Boot: initrd must skip sda2 (no UUID) and use sdb2.
p, dev, uuid, want = boot()
result("after interrupted commit the initrd falls over to sdb2", dev == "/dev/sdb2" and uuid == uB and ver(p) == "B", f"{dev} {uuid}")
rc, o = run(p, "nas-update --commit")
result("--commit completes and verifies", rc == 0 and "committed generation" in o, o.strip().splitlines()[-1])
rc, o = run(p, "nas-update --rollback")
result("--rollback after commit refused (recorded generation)", rc != 0 and "committed" in o, o.strip().splitlines()[-1])
# Next generation (C) from a committed state, power cut between the two boot
# partitions: sdb1 has C's files, sda1 still B's. --rollback must work.
run(p, "mkdir -p /tmp/x && mount -o ro /dev/vda /tmp/x && rm -f /srv/.nas-images/incoming/*")
p.sendline("cp /tmp/x/C/* /srv/.nas-images/incoming/ && nas-update")
p.expect(r"boot files installed on \S+sdb", timeout=900)
cut(p)
p, dev, uuid, want = boot()
result("cut between boot partitions: sda1 still boots B from sdb2", dev == "/dev/sdb2" and uuid == uB and want == uB, f"{dev} {uuid}")
rc, o = run(p, "nas-update --status"); print(o)
result("state recorded as staging before the boot-file swap", "STATE=staging" in o)
run(p, "mount -o remount,rw /boot && cp /boot/initrd.buffalo /boot/initrd.buffalo.new && sync")   # orphan: cut after the initrd copy
rc, o = run(p, "nas-update --rollback")
rc3, o3 = run(p, "mkdir -p /tmp/m && mount -o ro -t ext3 /dev/sdb1 /tmp/m && ls -a /boot /tmp/m; umount /tmp/m")
result("--rollback removes orphaned *.new on every boot partition", ".new" not in o3 and "uImage.buffalo" in o3, o3.strip().replace("\n", " ")[-200:])
result("--rollback after a cut mid-swap (previous gen committed) accepted", rc == 0, o.strip().splitlines()[-1] if o.strip() else "")
rc, o = run(p, "nas-update --status")
result("after rollback both boot partitions point at B", o.count(f"initrd -> {uB}") == 2, o.strip().replace("\n", " | ")[-300:])
rc, o = run(p, "nas-update --commit")
result("--commit after rollback re-mirrors B onto sda2", rc == 0 and "committed generation" in o, o.strip().splitlines()[-1])
off(p)
result("sda2 is B again", p2_uuid("sda.img") == uB, repr(p2_uuid("sda.img")))
# Damage sda2's copy (no /sbin/init, same UUID) to exercise the per-candidate fallback.
sh(f"dd if={t('sda.img')} of={t('p2.img')} bs=1M skip={P2[0]} count={P2[1]} status=none")
sh(f"debugfs -w -R 'unlink /sbin/init' {t('p2.img')}")
sh(f"dd if={t('p2.img')} of={t('sda.img')} bs=1M seek={P2[0]} conv=notrunc status=none")
p, dev, uuid, want = boot()
result("same-UUID copy without /sbin/init on sda2 is skipped, sdb2 boots", dev == "/dev/sdb2" and uuid == uB, f"{dev} {uuid}")
off(p)

# Only the damaged sda attached: no usable root anywhere -> rescue shell, not a panic.
p, dev, uuid, want = boot(disks=("sda.img",))
result("no usable root at all: initrd opens the rescue shell (no kernel panic)", dev is None)
cut(p)
# Repair sda2 from sdb2 on the host, then one disk only: nas-update must
# refuse instead of writing into /dev.
sh(f"dd if={t('sdb.img')} of={t('p2.img')} bs=1M skip={P2[0]} count={P2[1]} status=none")
sh(f"dd if={t('p2.img')} of={t('sda.img')} bs=1M seek={P2[0]} conv=notrunc status=none")
p, dev, uuid, want = boot(disks=("sda.img",))
result("single disk (sda) boots", dev is not None, f"{dev} {uuid}")
if dev:
    run(p, "mkdir -p /tmp/x && mount -o ro /dev/vda /tmp/x")
    rc, o = run(p, "nas-update")
    rc2, o2 = run(p, "ls -la /dev/sdb2 2>&1; echo")
    result("nas-update with sdb missing refused, nothing written to /dev", rc != 0 and "missing" in o and "No such file" in o2,
           o.strip().splitlines()[-1] if o.strip() else "")
    off(p)
else:
    cut(p)

print("\n=== SUMMARY ===")
for n, ok, d in RESULTS:
    print(f"{'PASS' if ok else 'FAIL'}  {n}")
print(f"{sum(1 for r in RESULTS if r[1])}/{len(RESULTS)} passed")
sys.exit(0 if all(r[1] for r in RESULTS) else 1)
