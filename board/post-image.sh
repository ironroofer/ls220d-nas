#!/bin/bash
# Build uImage.buffalo, initrd.buffalo, and the small GPT disk image
# using the Buffalo project's functions.sh. common_finish is not used.

cd "$CONFIG_DIR"

bootfs_type="ext3"
rootfs_type="ext4"

# shellcheck disable=SC1091
. ../scripts/functions.sh

# IT fix: upstream creates the boot staging dir in common_finish, which this
# tree does not use. Without it every bootfs_copy fails.
bootfs_prep

gen_appended_uImage
generate_initrd_uboot
bootfs_dtb_copy
create_image

exit 0
