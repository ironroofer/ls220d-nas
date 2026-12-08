#!/usr/bin/env python3
"""QEMU userspace test of the LS220D image (armv7 'virt' machine, test kernel).
Not the Armada 370 kernel: that one cannot boot in QEMU. Test-only changes are
made to a COPY of rootfs.ext2 (console shell on ttyAMA0, test SSH key)."""
import pexpect, subprocess, sys, time, os, shutil, re
Q=os.path.dirname(os.path.abspath(__file__))  # put testkey(.pub) and linux-6.12.x/ here
IMG=sys.argv[1]
K=f"{Q}/linux-6.12.121/arch/arm/boot/zImage"
root=f"{Q}/test-root.ext2"; d1=f"{Q}/d1.img"; d2=f"{Q}/d2.img"
os.environ["PATH"]+=":/usr/sbin:/sbin"
LOG=open(f"{Q}/qemu-console.log","w")
def sh(c): return subprocess.run(c,shell=True,capture_output=True,text=True)
shutil.copy(IMG,root)
for d in (d1,d2):
    sh(f"rm -f {d}; truncate -s 256M {d}")
# test-only tweaks on the copy
sh(f"debugfs -R 'dump /etc/inittab {Q}/inittab.orig' {root}")
t=open(f"{Q}/inittab.orig").read()+"\nttyAMA0::respawn:-/bin/sh\n"
open(f"{Q}/inittab.test","w").write(t)
pub=open(f"{Q}/testkey.pub").read()
open(f"{Q}/ak.test","w").write(pub)
for src,dst in ((f"{Q}/inittab.test","/etc/inittab"),(f"{Q}/ak.test","/etc/ssh/authorized_keys")):
    r=sh(f"debugfs -w -R 'rm {dst}' {root}; debugfs -w -R 'write {src} {dst}' {root}")
def boot():
    cmd=(f"qemu-system-arm -M virt -cpu cortex-a15 -m 256 -nographic -no-reboot "
         f"-kernel {K} -append 'root=/dev/vda ro rootwait console=ttyAMA0' "
         f"-drive if=none,file={d2},format=raw,id=b -device virtio-blk-device,drive=b "
         f"-drive if=none,file={d1},format=raw,id=a -device virtio-blk-device,drive=a "
         f"-drive if=none,file={root},format=raw,id=r -device virtio-blk-device,drive=r "
         f"-netdev user,id=n,hostfwd=tcp::2222-:22,hostfwd=tcp::4445-:445,hostfwd=tcp::18080-:8080 "
         f"-device virtio-net-device,netdev=n")
    p=pexpect.spawn(cmd,encoding='utf-8',timeout=300,logfile=LOG)
    return p
P='# '
N=[0]
def run(p,c,t=120):
    N[0]+=1; m=f"__E{N[0]}__"
    p.sendline(f'{c}; echo "__E""{N[0]}__"'); p.expect(m+r"\r*\n",timeout=t); return p.before
# boot 1: create md + fs (first-install step), then power off
p=boot(); p.expect('please press Enter|# ',timeout=300); time.sleep(20); p.sendline('')
p.expect(r'# $')
print(run(p,'mdadm --create /dev/md1 --run --level=1 --raid-devices=2 --metadata=1.2 /dev/vdb /dev/vdc 2>&1 | tail -2'))
print(run(p,'mkfs.ext4 -q -L BRDATA /dev/md1 && echo MKFS_OK',300))
p.sendline('sync; poweroff -f'); p.expect(pexpect.EOF,timeout=120)
# boot 2: normal boot
p=boot(); p.expect('please press Enter|# ',timeout=300)
time.sleep(90); p.sendline(''); time.sleep(2)
out={}
for c in ['uname -a','cat /proc/mdstat','mount | grep -E " / | /srv |/var "','ls /etc/init.d',
          'ps -o pid,rss,args','free -k','grep -iE "avahi|Service .*established|Server startup" /var/log/messages | tail -8',
          'smbd -b | grep -iE "^ *Samba version|vfs_fruit|VFS_FRUIT" | head; smbd -V',
          'testparm -s 2>/dev/null | grep -iE "min protocol|fruit|vfs objects"',
          'printf "testpass\\ntestpass\\n" | smbpasswd -s -a nas && echo SMBPW_OK',
          'sshd -T 2>/dev/null | grep -iE "^(passwordauthentication|kbdinteractiveauthentication|permitrootlogin|authenticationmethods|pubkeyauthentication) "',
          'ls /dev/mtd* 2>&1; which fw_setenv flashcp 2>&1; ls /etc/fw_env.config 2>&1',
          'cat /run/nas/last-alert 2>&1; cat /srv/.nas-config/logs/alert.log | tail -3',
          ]:
    out[c]=run(p,c,180)
for k,v in out.items(): print(f"### {k}\n{v}")
# host-side checks while guest runs
time.sleep(5)
for c in ["smbclient -p 4445 -m SMB3 -U nas%testpass //127.0.0.1/timemachine -c 'ls; mkdir it-test; ls' 2>&1 | tail -5",
          "smbclient -p 4445 -m SMB2 --option='client max protocol=SMB2_10' -U nas%testpass //127.0.0.1/share -c ls 2>&1 | tail -2",
          "smbclient -p 4445 -m SMB3 -U nas%testpass -L //127.0.0.1 2>&1 | tail -6",
          f"ssh -p 2222 -i {Q}/testkey -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o BatchMode=yes root@127.0.0.1 'echo SSH_KEY_OK; uptime' 2>&1 | tail -2",
          "ssh -p 2222 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o PreferredAuthentications=password,keyboard-interactive -o PubkeyAuthentication=no -o BatchMode=yes root@127.0.0.1 true 2>&1 | tail -1",
          "curl -s --max-time 20 http://127.0.0.1:18080/status.json"]:
    print(f"### HOST {c}\n{sh(c).stdout}{sh('true').stderr}")
time.sleep(120)
print("### idle after 2 min\n"+run(p,'free -k; ps -o pid,rss,args; cat /proc/meminfo | head -6'))
print("### smbd mdns check\n"+run(p,'cat /var/run/avahi-daemon/pid 2>/dev/null; netstat -lnup 2>/dev/null | grep 5353; netstat -lntp 2>/dev/null'))
p.sendline('poweroff'); 
try: p.expect(pexpect.EOF,timeout=120)
except Exception: p.terminate(force=True)
