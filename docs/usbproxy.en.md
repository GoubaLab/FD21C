# RevC4.6 USBProxy v0.2.0

> **语言 / Language:** [中文](usbproxy.md) · English

This version adds a transport-layer USB proxy on the existing two-layer PCB: the real device is accessed by libusb on the control computer, and the FD21C presents the proxy device to another host on the TARGET port. It prioritizes **full-speed HID and low-data-rate control / interrupt / bulk devices**. Joint testing of the production C state machine, real Facedancer objects, and a simulated source USB device has passed; enumeration, timing, throughput, and compatibility have not yet been validated on physical RevC4.6 hardware.

```text
Real USB device ──USB── Control computer ──CONTROL/CH341 serial── FD21C ──TARGET── Target host
                             │
                        fd21c-proxy / GUI
```

The real device connects to a separate USB port on the control computer; the current PCB's TARGET is a USB device port and cannot act as a USB host for a real device, nor does it output VBUS to the real device. CONTROL supplies the whole board's power and the serial port. The control computer and the target host can be the same machine, but using two computers makes it easier to distinguish the source device from the proxy device; if a duplicate VID/PID appears on the same computer, use the source device's bus number/address to select it, and do not automatically connect to the first match.

## Installation and usage

Install the host tool and the locked version of Facedancer from this project's directory, following the same method as the main README:

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -e './host[facedancer,test]'

# Reads only the specified source device's descriptors; does not open the CONTROL serial port, claim the interface, or detach the driver.
fd21c-proxy --vid 0x1234 --pid 0x5678 --dry-run

# Starts after confirming the descriptors are acceptable; the port, VID, and PID must be replaced with actual values.
fd21c-proxy --port /dev/cu.wchusbserialXXXX --vid 0x1234 --pid 0x5678

# When there are multiple units of the same model, select the exact serial number, or specify the bus number and address as a pair.
fd21c-proxy --port /dev/cu.wchusbserialXXXX --vid 0x1234 --pid 0x5678 --serial ABC123
fd21c-proxy --port /dev/cu.wchusbserialXXXX --vid 0x1234 --pid 0x5678 --bus 1 --address 5
```

On Windows, activate with `.venv\Scripts\activate`, and the port is, for example, `COM4`. VID/PID are parsed as hexadecimal, with or without the `0x` prefix; the serial number is matched strictly. The bus number/address may change after unplugging and replugging. Without a serial number or bus qualifier, only exactly one matching device is allowed; not found, multiple matches, non-full-speed, or unsupported descriptors are all rejected before connecting the TARGET. If a serial number is specified, only candidate devices with the same VID/PID are opened to read the serial number.

The USBProxy mode of the GUI `fd21c-gui` provides VID/PID, an optional serial number, and a pre-check button, using the same implementation. The command line defaults to 921600 baud; `--baud 115200` is only suitable for diagnostics or lower-speed experiments. Ctrl+C stops and cleans up; the abnormal exit code is 1, and the interrupt exit code is 130.

The Python dependencies include `libusb1`; the operating system must also provide a working libusb backend and access permission to the selected USB device. Linux may need a udev rule for that device; the Windows source interface may need a user-space driver suitable for libusb; macOS is affected by system-driver occupation and access restrictions. The program only attempts to detach the driver of the selected source device, and exits with an error if detaching or claiming fails. **The CONTROL CH341 serial driver should be kept** and must not be mistakenly swapped for the driver the source device needs. The cross-platform entry points are implemented, but physical driver compatibility on each system still needs verification.

## Support boundaries

| Item | Scope of this version |
|---|---|
| Source device speed | Full speed 12Mbit/s; low speed, high speed, and SuperSpeed are rejected |
| Endpoints | Non-zero endpoint numbers 1–7, independent in each direction; bulk, interrupt |
| Maximum packet size | bulk 8/16/32/64 bytes; interrupt 1–64 bytes; EP0 8/16/32/64 bytes |
| Descriptors, control transfers | Up to 4096 bytes each; pre-checks on descriptor length, interface/endpoint counts, address, packet size, and type |
| Interfaces | Multiple interfaces are allowed; alternate 0 only, and devices containing other alternates are rejected; SET_INTERFACE returns STALL |
| HID | report descriptor and forwarding of GET/SET_REPORT, GET/SET_IDLE, GET/SET_PROTOCOL; interrupt IN/OUT |
| Not supported | hub, isochronous, remote wake, USB host mode, raw bus capture, raw handshake-timing reproduction |

Many ordinary keyboards and mice are actually **low-speed** devices and will be rejected by this version; run the pre-check first. Full-speed HID also does not mean every model is automatically compatible: large reports, a strict 1 ms deadline, special reset flows, system-driver restrictions, device authentication, and application protocols can all affect the result. Low-data-rate bulk only means the transfer type is available; it does not mean that all storage, network-adapter, or similar device protocols have been implemented or validated.

The 144MHz CPU and 12Mbit/s USBFS do not eliminate the CONTROL serial bottleneck. Before deducting protocol, acknowledgment, and scheduling overhead, the theoretical one-way byte rate of 921600 8N1 is about 92KB/s; the actual effective data rate is lower. This version does not promise to reach this ceiling or to preserve the source device's polling interval.

## Enumeration and power description

After caching the device/configuration descriptors, the device, interface, HID, and endpoint descriptors are returned with their original bytes; the power fields of the configuration header are explicitly changed to **self-powered, no remote wake, bMaxPower=1 (2mA)**. The reason is that this board is powered by CONTROL, and the real source device is also powered by the control computer. 2mA is the descriptive budget for TARGET-side VBUS detection and still needs to be verified on physical hardware; this setting must not be taken as a power-consumption measurement conclusion. The pre-check JSON lists these three modifications, so this version is not a byte-for-byte transparent copy. Other descriptors such as strings and the HID report continue to be read from the source device.

- SET_ADDRESS only sets the TARGET address and is not sent to the source device.
- SET_CONFIGURATION first has libusb actually set the source configuration, claim the interface, and initialize it, then completes the TARGET status stage, and then enables the target endpoints through the firmware configuration ticket. Even reselecting the same configuration re-sets the source device; if any step fails or is cancelled by a new SETUP/reset, the TARGET is disconnected to avoid the two sides having different configurations.
- Source configuration initialization clears endpoint halts; a boot HID is restored to report protocol, and HID sets idle=0 (a source interface that does not support SET_IDLE is allowed to STALL). A TARGET bus reset or VBUS loss clears the demands, address, and configuration and cancels the source configuration, and the next enumeration reinitializes it.
- GET_CONFIGURATION, GET_INTERFACE, and GET_STATUS are generated from the proxy state; the device GET_STATUS reports self-powered, with the remote-wake bit 0. SET_FEATURE(remote wake) is not supported and returns STALL.
- Endpoint SET/CLEAR_FEATURE(HALT) operates on the source device first, and synchronizes the TARGET after success; the source-side PIPE is not silently cleared. GET_STATUS(endpoint) reflects the TARGET's actual halt state.

These rules are implemented specifically for this board's backend and circuit constraints, and cannot guarantee that all of a device's internal application state can be recovered by a standard USB reset or reconfiguration.

## Data scheduling, failure, and exit

IN reads the source endpoint only after the target host generates a demand; on a no-data timeout the demand is retained, polling one item every 5 ms by default, with a single read timeout of 2 ms. The firmware reports each endpoint's first NAK only once, so retaining the demand is necessary to subsequently resume the transfer. Each endpoint has at most one demand, and the backend stops reading while there is a packet pending to send; the endpoints are serviced in rotation, and no unbounded data queue is built. `b''` is sent as a real ZLP, while `None` is used only for a filter to drop data. Data polling stops while the TARGET is suspended.

Control and OUT transfers wait at most 100ms by default and do not automatically resend requests that have side effects. On an OUT timeout, short write, configuration-initialization failure, or unplug, the TARGET is disconnected and an error is raised; "delivery uncertain" means it cannot be confirmed whether the real device has already executed, so it cannot be safely retried blindly. **An OUT packet already ACKed by the TARGET hardware cannot be recalled:** the program writes to the real device only after it receives the event, and a subsequent source-device STALL affects subsequent TARGET transactions but cannot change an ACK that has already been sent. This is therefore a transport-layer proxy and does not provide transactional atomicity across the two buses.

The libusb configuration, claim, and operating-system driver interface-switching have no unified user-space timeout parameter, so these calls cannot be promised to finish within 100ms either; the firmware lost-link protection and the exception cleanup serve as fallbacks. A bounded data queue does not guarantee that the deadlines of all hosts and devices can be met.

When the source device is idle, a read-only GET_STATUS is sent about every 250ms to detect its presence: NoDevice immediately disconnects the TARGET, a 10ms heartbeat timeout exits only after three consecutive failures, and a single delay is allowed to recover. The real detection time is also affected by operating-system scheduling and other transfers. On exit it releases the claimed interface, makes a best effort to restore the original configuration, reattaches the driver that this program actually detached, and finally closes the handle. An unplug or a system refusal to reattach is logged as an error; recovery of the previous application's internal state cannot be guaranteed.

## Facedancer filters and logging

`FD21CProxyDevice` inherits from the pinned upstream version of `USBProxyDevice`, implements a per-instance libusb handle and state, and supports `USBProxyFilter`'s IN-token, IN/OUT-data, and class/vendor control filter hooks. The managed standard enumeration, address, configuration, status, and halt requests are handled by this board's adaptation layer and **do not pass through the general filters**; the old `USBProxySetupFilters` is explicitly rejected, and not all upstream proxy scripts or filters can be treated as usable without modification.

```python
from facedancer.filters import USBProxyFilter
from fd21c.proxy_device import FD21CProxyDevice

class Observe(USBProxyFilter):
    def filter_in(self, endpoint, data):
        print(endpoint, bytes(data).hex())
        return endpoint, data

# source is an already-selected RealUSBDevice whose lifecycle you own; backend is an FD21CBackend.
proxy = FD21CProxyDevice(source, filters=[Observe()])
proxy.backend = backend
# connect/service_irqs/close follow the try/finally lifecycle in proxy.py.
```

A filter returning `None` means it absorbs/handles the request itself, and the adaptation layer does not additionally ACK; a control filter that needs an ACK should call `request.acknowledge()` explicitly. Dropping or redirecting IN data does not clear the as-yet-unsatisfied demand on the original endpoint; a redirect must not exceed the target endpoint's packet size or occupy an already-busy endpoint. Application filters must return quickly, as the adaptation layer cannot interrupt arbitrary blocking Python code.

`--log transfers.jsonl` records transfer-level events such as SETUP, configuration, data, and STALL, including the payload hex and the host monotonic clock. It is **not a raw USB packet capture**; it has no complete tokens, PIDs, NAK retries, SOFs, or precise physical-bus timestamps, and must not be treated as the output of a hardware USB analyzer.

v0.6 adds a separate `--request-log requests.jsonl` that records the backend SETUP fields, IN submission/completion, OUT, STALL, and exceptions, with a default limit of 16MiB. It keeps the existing `--log` format and append semantics; both can be enabled at once but must not point to the same file. The GUI's "request log" uses the new parameter. For the log quota, the distinction between an active STALL and an unhandled request, and the `fd21c --port PORT recover` steps, see [general platform debugging](platform-debugging.md). When the real device's write status is uncertain, the proxy stops and does not retry the write automatically.

## Validation and hardware acceptance

Automated checks without physical devices:

```sh
python -m pytest -q tests/test_proxy_host.py tests/test_proxy_c_integration.py tests/test_proxy_usb_lifecycle.py
```

They cover enumeration of the actual C state machine and the Python backend, local handling of SET_ADDRESS, configuration status ACK/cancellation, HID control, ZLP, recovery after a first-IN timeout, OUT, HALT clearing, unplug, VBUS loss, filters, and libusb driver/handle cleanup. The tests inject the USB source, the serial port, and host tokens, and do not open a real USB or serial port.

Physical validation requires first completing power, the 144MHz/USB clocks, ROM flashing, and the standalone loopback check per `bring-up.md`, then running the pre-check and proxy against one controllable full-speed HID. The target host checks the device/configuration/report descriptors, bidirectional HID reports, protocol/idle requests, repeated enumeration/reset, unplug during idle and sustained transfers, suspend recovery, halt clearing on both sides, and source-driver recovery after stopping. Low-data-rate bulk additionally tests effective throughput and timeouts, and the results should be recorded per device model, system, and firmware version; full device compatibility cannot be inferred from simulation tests.
