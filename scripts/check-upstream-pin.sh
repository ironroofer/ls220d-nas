#!/bin/sh
# Fails the build unless the Buildroot_for_Buffalo checkout is the commit this
# tree was reviewed against (issue #24). The files this build actually uses
# are also checked by hash, so a tarball checkout works too.
# Set LS220D_ALLOW_UNPINNED=1 only for a deliberate, re-reviewed bump.
# Usage: check-upstream-pin.sh <Buildroot_for_Buffalo dir>
set -eu
up=${1:?Buildroot_for_Buffalo dir}
PIN=9ce7481640dfc0b54b20c504d389562fd79b2385
bad=0
if git -C "$up" rev-parse HEAD >/dev/null 2>&1; then
	head=$(git -C "$up" rev-parse HEAD)
	[ "$head" = "$PIN" ] || { echo "check-upstream-pin: upstream is $head, pinned $PIN" >&2; bad=1; }
	git -C "$up" diff --quiet HEAD -- scripts custom kernel patches \
		|| { echo 'check-upstream-pin: upstream scripts/custom/kernel/patches have local changes' >&2; bad=1; }
fi
while read -r sum f; do
	echo "$sum  $up/$f" | sha256sum -c --quiet - >/dev/null 2>&1 \
		|| { echo "check-upstream-pin: $f does not match the pinned hash" >&2; bad=1; }
done <<'SUMS'
2ef7e2e37afeb173312ae1018ac67889d322eaa0ea00692f0e52628f8383155f scripts/functions.sh
597cfe9b4768e8a979502ebd41bc76e54f7211dff9c75dd43a20a2a0b33c3cd9 custom/armhf_shim
SUMS
if [ "$bad" != 0 ]; then
	[ "${LS220D_ALLOW_UNPINNED:-0}" = 1 ] && { echo 'check-upstream-pin: OVERRIDDEN by LS220D_ALLOW_UNPINNED=1' >&2; exit 0; }
	exit 1
fi
echo "check-upstream-pin: OK ($PIN)"
