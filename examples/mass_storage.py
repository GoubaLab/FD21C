#!/usr/bin/env python3
#
# Ported from Facedancer's examples/mass-storage.py for the FD21C RevC4.6 package.
#
"""USB mass storage emulation backed by a raw disk image file.

Run:    python -m fd21c.runner --port COMx examples/mass_storage.py disk.img
Image:  python scripts/make_disk_image.py disk.img [--size-mib N] [--label LABEL]

The device class comes from the local ``umass`` package (examples/umass), which
is a verbatim port of facedancer/devices/umass with absolute imports.
"""

import sys
import logging

from facedancer import main

from umass import RawDiskImage
from umass import USBMassStorageDevice


def create_device(filename):
    """ Opens the disk image and creates the mass storage device. """

    # open our disk image
    disk_image = RawDiskImage(filename, 512, verbose=3)

    # create the device
    device = USBMassStorageDevice(disk_image)

    # FD21C package power convention: the TARGET only detects VBUS, the board has
    # no remote-wakeup path, and the current budget is 2 mA.
    for configuration in device.configurations.values():
        configuration.self_powered = True
        configuration.supports_remote_wakeup = False
        configuration.max_power = 2

    return device


if __name__ == "__main__":
    # usage instructions
    if len(sys.argv) == 1:
        print("Usage: mass_storage.py disk.img")
        sys.exit(1)

    # get disk image filename and clear arguments
    filename = sys.argv[1]
    sys.argv = [sys.argv[0]]

    device = create_device(filename)


    async def hello():
        """ Waits for the host to connect, and then says hello. """

        logging.info("Waiting for the host to connect.")
        await device.wait_for_host()
        logging.info("Host connected!")


    main(device, hello())


# Creating a disk image for testing (offline, no hardware needed):
#
#    python scripts/make_disk_image.py disk.img --size-mib 1 --label FD21C
#
# Upstream's equivalent, for reference:
#
#    dd if=/dev/zero of=disk.img bs=1M count=100
#    mkfs -t ext4 disk.img
#    mount -t auto -o loop disk.img /mnt