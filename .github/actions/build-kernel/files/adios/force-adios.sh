#!/system/bin/sh

# OnePlus init.rc scripts force bfq at boot, overriding the kernel's
# CONFIG_MQ_IOSCHED_DEFAULT_ADIOS default. Wait until boot completes and the
# vendor scripts have run, then restore ADIOS on the block devices.
while [ "$(getprop sys.boot_completed)" != "1" ]; do
    sleep 2
done

sleep 15

for q in /sys/block/sd*/queue/scheduler /sys/block/mmcblk*/queue/scheduler; do
    [ -w "$q" ] && echo "adios" > "$q"
done
