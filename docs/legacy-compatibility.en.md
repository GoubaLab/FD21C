# Stock Facedancer21 tool compatibility mode

> **语言 / Language:** [中文](legacy-compatibility.md) · English

This mode targets the user-specified [Great Scott Gadgets / Facedancer](https://github.com/greatscottgadgets/facedancer), interfacing through the original GoodFET/MAXUSB serial protocol and a virtual MAX3421E device register set, and does not require modifying the original tool's Python source. As of v0.4.0 it runs in the **same firmware** as the modern FD21C interface; the RevC4.6 PCB is unchanged, and the CPU is still 144 MHz.

## Firmware and auto-detection

Flash this package's single `fd21c-revc4.6.bin`; to build from source run `make -j4`. The default is 115200: a legacy tool enters the GoodFET interface after it receives the stock startup announcement and sends the original handshake; a modern v0.4 host tool detects it via INFO and then negotiates the high speed. To switch between stock scripts and USBProxy, just end the current tool and start another one; no reflashing is needed.

A modern tool automatically returns to the wait state on a normal exit. On an abnormal force-quit, a serial disconnect, or a legacy script being reopened repeatedly, first keep the serial port free of traffic for at least 5 seconds before retrying; a legacy client waits only about 2 seconds, so starting immediately may time out first. For a reliable reset you can also use the board's RESET. Do not run two tools holding CONTROL at the same time. For the detailed contract, see [unified-protocol.md](unified-protocol.md). The old v0.3 dual-firmware scheme is retained only as archived history.

## Using unmodified legacy scripts

The upstream library removed the old device API in 3.0, so legacy scripts should be placed in a separate Facedancer 2.9 environment; you cannot simply drop legacy scripts into a 3.x environment and then claim the hardware is incompatible. The pinned legacy library source is the official `2.9.0` tag, commit `664c865464f76d67712d06ddda75ae91ee6a495a`.

```sh
python3 -m venv .venv-legacy
source .venv-legacy/bin/activate
python -m pip install 'facedancer @ git+https://github.com/greatscottgadgets/facedancer.git@664c865464f76d67712d06ddda75ae91ee6a495a'

# The original script repository and source are left unmodified.
git clone --branch 2.9.0 --depth 1 https://github.com/greatscottgadgets/facedancer.git facedancer-2.9.0
export BACKEND=goodfet
export GOODFET=/dev/cu.wchusbserialXXXX
python facedancer-2.9.0/legacy-applets/facedancer-umass.py /path/to/test-disk.img
```

Replace `GOODFET` with the actual CONTROL serial port (`COM4` etc. on Windows), and set the environment variables according to the shell you use. Selecting the port and the upstream library's `BACKEND=goodfet` are normal runtime configuration, not script modifications. The test disk image should be an ordinary read/write file you prepare yourself; the script uses it as a simulated USB disk, and writes are implemented by that upstream script. CONTROL supplies power, and TARGET connects to the target USB host.

Note the original tool's DTR auto-reset assumption: the original GoodFET client toggles DTR quickly and does not guarantee the pulse hold time required by this board's reset circuit. The digital tests only record these calls and do not fabricate a successful physical reset. After a normal release, the unified firmware resends the startup announcement and does not rely on this fast DTR toggle; abnormal recovery can be handled with the 5-second idle or RESET described above, but the actual DTR timing still needs verification on physical hardware. While waiting for the first valid command, the firmware periodically sends the stock startup announcement, so that it is not receivable only at the instant of power-on.

## Implemented protocol scope

- GoodFET `app/verb/length` frames, the stock startup announcement, connection confirmation, echo, the application list, and the four fixed virtual identity/clock bytes that the original tool reads during initialization.
- The setup and SPI read/write of the MAXUSB `0x40` application; the MAX3421E device-side registers, the SETUP/OUT/IN FIFOs, byte count, ACKSTAT, IRQ, connect/reset, and STALL/toggle synchronized with the actual USB events.
- Keeps the original MAXUSB endpoint directions: EP0 control, EP1 OUT, EP2 IN, EP3 IN, with the FIFO holding at most 64 bytes per packet. The number of interfaces, the device descriptors, and the application behavior are still provided by the original script.
- Configuration is enabled after the correct status ACK, and SET_ADDRESS takes effect based on the actual status ACK; OUT reads and IRQ clearing are kept separate to avoid reusing the FIFO prematurely.
- Over-length/unknown commands are explicitly rejected; arbitrary CH32 memory reads/writes are not provided, and MSP430 debug commands are not mapped to real MCU addresses. The virtual clock bytes are not a 144 MHz measurement result.

Compatibility mode preserves the original script's descriptors and application logic and **does not automatically rewrite the power, bMaxPower, or remote-wake declarations**. A declaration made by the original script does not mean this board has the corresponding physical capability, nor can it be taken as board-level power consumption, USB electrical compliance, or production certification having passed; these must be verified separately against this board's circuit and actual measurements. This differs from the modern `fd21c-proxy`, which normalizes the power description for this board.

The current PCB does not provide the port role and VBUS output required by a USB host. The software compatibility layer does not yet implement MAX external GPIO, SPI electrical timing, remote wake, POWERDOWN, or endpoint-disable control, and it does not provide arbitrary malformed wire-level USB packets; these unimplemented software items do not amount to an assertion that the CH32 hardware can never support them. The corresponding write requests are explicitly rejected. EP2 IN keeps double-buffered semantics and EP3 IN keeps single-buffered semantics; it cannot be claimed that the entire MAX3421E has been replicated cycle by cycle. One specific timing boundary: after the last control-IN packet completes, the production USB core automatically receives the status OUT, and does not fully replicate the register-level gating by which the original MAX keeps returning NAK to the status OUT while ACKSTAT is not set. The verified original MAXUSBApp always sets ACKSTAT when writing the byte count and is unaffected by this difference; any script that directly manipulates ACKSTAT timing cannot be considered equivalent on this basis.

## What exactly was validated

The tests compile the production `legacy_transport.c`, `legacy_maxusb.c`, and `usb_core.c` into a host shared library, using unmodified upstream Python sources; only the serial hardware object is replaced, and the TARGET USB tokens are simulated. The legacy library runs in a separate subprocess and does not pollute the existing 3.x environment.

- The official 2.9.0 `Facedancer`, `GoodFETMonitorApp`, and `GoodfetMaxUSBApp`: the original startup handshake, monitor commands, and MAXUSB initialization.
- The `goodfet` backend retained in the project's pinned 3.x source: compatible with the original handshake and the register client, which does not amount to claiming that the legacy MAXUSB backend in 3.x can support every new API.
- The official 2.9.0 `USBMassStorageDevice` and `facedancer-umass.py`: the script file is executed as-is via `runpy`; this validates enumeration, address, configuration, MAX_LUN, SCSI INQUIRY/READ_CAPACITY, READ(10) reading 512 bytes returned across 8 packets of 64 bytes, WRITE(10) writing 512 bytes in 8 OUT packets, and then reading it back byte by byte via READ(10); it also verifies that only the target sectors of the temporary disk image change, and finally exits normally. The test image is only a temporary file generated for the test.
- The Python3 `facedancer-keyboard.py` from the early GoodFET official repository, commit `2c00d305488a959116d73ab7f742bc80e6b3e326`: the original script and the original `Facedancer.py` / `MAXUSBApp.py` / USB classes are executed via `runpy`, validating the device/configuration/43-byte report descriptor, address/configuration, 16 IRQ-driven raw HID reports, and exit. No Python 2 transpilation is used, and the upstream handlers are not rewritten.
- Endpoint FIFO packetization, OUT occupation and release, ZLP, control OUT / repeated ACKSTAT, configuration cancellation on a new SETUP and on reset/VBUS, HALT/clear toggle, IN double-buffer BUSY retry of the original request, as well as framing/overflow/timeout recovery and explicitly rejected commands.

The upstream originals are located in `tests/legacy_vendor/`: GSG Facedancer2.9.0 retains 55 original files and the original BSD LICENSE; the early GoodFET keyboard's minimal dependencies retain 12 original files. Both sets have per-file SHA256 manifests. The GoodFET checkout does not include a root LICENSE file, and its official FAQ states explicitly that the client/firmware use the 3-clause BSD, so a `LICENSE-NOTICE.md` is attached to record the source of that statement rather than fabricating an upstream file. The actual pass counts and results are as given in the release package's `Validation/`. Run:

```sh
python -m pytest -q tests/test_legacy_c_integration.py tests/test_unified_c_integration.py
```

This is not a whitelist of all historical scripts, nor a proof that all historical scripts have passed. Some historical examples in 2.9.0 have been changed to configurations unsuitable for the original MAXUSB, such as the 512-byte endpoint maximum packet in `USBKeyboard.py` and `USBFtdi.py`; others depend on GreatFET-specific endpoints or extra dependencies. In contrast, although the early GoodFET keyboard's MPS field is filled with 16384, the original serializer writes it high-byte first, so after running, the descriptor is actually `07 05 83 03 40 00 0a`, i.e. 64 bytes; the tests validate that actual result and must not judge by the Python integer alone. The tests do not silently alter their descriptors to manufacture a "passes as-is" result. If the source is itself invalid on the original Facedancer21 or depends on other hardware, serial-protocol compatibility cannot automatically fix it.

Real RevC4.6 flashing, DTR reset, electrical enumeration, throughput, latency, and operating-system driver acceptance have not yet been performed. The digital model passing only proves that the listed source and protocol paths work together; a physical-board compatibility list requires keeping test records per specific script version, OS, serial driver, and target host.

The unified-runtime additional regression links the production `unified_runtime.c` directly, running the original storage script → modern bulk backend → original keyboard script → USBProxy for two consecutive rounds. Serial open/close does not reset the MCU model; the whole test initializes only once, and it validates the 115200/921600 speed switch, release, and USB session cleanup. The physical-validation limitations still apply.
