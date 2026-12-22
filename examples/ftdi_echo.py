#!/usr/bin/env python3
#
# Ported from Facedancer's examples/ftdi-echo.py for the FD21C RevC4.6 package.
#
"""FTDI USB-to-serial emulation that echoes host text back in UPPERCASE.

Run: python -m fd21c.runner --port COMx examples/ftdi_echo.py

The device class comes from the local ``ftdi`` module (examples/ftdi.py), a
verbatim port of facedancer/devices/ftdi.py with absolute imports.
"""

import logging

from facedancer import main

from ftdi import FTDIDevice

device = FTDIDevice()

# FD21C package power convention: the TARGET only detects VBUS, the board has
# no remote-wakeup path, and the current budget is 2 mA.
for configuration in device.configurations.values():
    configuration.self_powered = True
    configuration.supports_remote_wakeup = False
    configuration.max_power = 2


async def send_hello():
    """ Waits for the host to connect, and then says hello. """

    logging.info("Waiting for the host to connect.")
    await device.wait_for_host()
    logging.info("Host connected!")

    logging.info("Telling the user hello...")
    device.transmit("Hello! Welcome to the FTDI demo.\n")
    device.transmit("Enter any text you'd like, and we'll send it back in UPPERCASE.\n")


def uppercasize(data):
    """ Convert any received data to uppercase. """

    # Convert the data to uppercase...
    uppercase = data.decode('utf-8').upper()

    # ... convert serial line endings to Python line endings...
    uppercase = uppercase.replace('\r', '\n')

    # ... and transmit our response.
    device.transmit(uppercase)


# Override the serial data handler by adding a singleton method on our object.
# This is an easy way to create one-off objects. :)
device.handle_serial_data_received = uppercasize


if __name__ == "__main__":
    main(device, send_hello())