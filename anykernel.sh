### AnyKernel3 Ramdisk Mod Script
## osm0sis @ xda-developers
## onclite-oc

### AnyKernel setup
# global properties
properties() { '
kernel.string=Hyperion Android 13 Kernel by ayankarmakar913 (SDM632 | BakaSU + SUSFS + DroidSpaces + OC)
do.devicecheck=1
do.modules=0
do.systemless=1
do.cleanup=1
do.cleanuponabort=0
device.name1=onclite
device.name2=onc
device.name3=Redmi 7
device.name4=Redmi Y3
supported.versions=
supported.patchlevels=
supported.vendorpatchlevels=
'; } # end properties

# boot shell variables
BLOCK=boot;
IS_SLOT_DEVICE=0;
RAMDISK_COMPRESSION=auto;
PATCH_VBMETA_FLAG=auto;

# import functions/variables and setup patching - see for reference (DO NOT REMOVE)
. tools/ak3-core.sh;

# boot install
split_boot;
flash_boot;
## end boot install
