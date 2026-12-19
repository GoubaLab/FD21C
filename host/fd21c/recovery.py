"""Explicit recovery starts a fresh, detached session; it never replays work."""

from dataclasses import asdict
import logging
import math
import time

from .client import Client, SESSION_BAUDS, UNIFIED_LINK_FEATURE
from .protocol import ProtocolError
from .telemetry import active_trace

# Runtime requires strictly more than 5000 ms of RX silence. Keep margin for
# its service tick; the port stays closed throughout this wait.
QUIET_SECONDS = 5.25
log = logging.getLogger(__name__)


def recover_link(port, *, baud=921600, timeout=0.5, trace=None):
    """Call only after stopping other CONTROL clients and closing a failed one.

    Returns after a new nonce session has been checked and cleanly released.
    `recovered` describes CONTROL and detached TARGET state. `ready` additionally
    requires the normal clocks and no firmware fault; it is not a USB wire test.
    """
    if not isinstance(port, str) or not port.strip():
        raise ValueError("An explicit CONTROL port is required")
    if baud not in SESSION_BAUDS or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Invalid recovery baud or timeout")
    trace = active_trace() if trace is None else trace
    trace_failed = False

    def emit(event, **fields):
        nonlocal trace_failed
        if trace_failed:
            return
        try:
            trace.emit(event, **fields)
        except Exception:
            trace_failed = True
            try:
                log.warning("FD21C recovery log failed; recovery continues without logging", exc_info=True)
            except Exception:
                # A custom logging handler must not replace the link result.
                pass

    emit("recovery.started", port=port, quiet_seconds=QUIET_SECONDS,
         requested_baud=baud, replayed_commands=0)
    try:
        time.sleep(QUIET_SECONDS)
        with Client.open(port, baud=baud, timeout=timeout) as client:
            info = client.info()
            if not info.features & UNIFIED_LINK_FEATURE:
                raise ProtocolError("Recovery requires the unified firmware; no reset command was sent")
            state = client.state()
            detached = not (state.flags & ((1 << 1) | (1 << 6)) or
                            state.tx_busy_mask or state.out_ready_mask or
                            state.configuration or state.address)
            if not detached:
                raise ProtocolError("Recovery did not reach a clean detached TARGET state")
            clocks_ok = (info.sysclk_hz, info.usbclk_hz) == (144_000_000, 48_000_000)
            ready = clocks_ok and bool(state.flags & (1 << 5)) and not bool(state.flags & (1 << 7))
            result = {"recovered": True, "ready": ready, "target_detached": True,
                      "target_usb_tested": False, "replayed_commands": 0,
                      "quiet_seconds": QUIET_SECONDS,
                      "session_baud": client.transport.baud,
                      "info": asdict(info), "state": state.as_dict()}
        # RELEASE and serial close must succeed before reporting completion.
        emit("recovery.complete", **result)
        return result
    except BaseException as exc:
        emit("recovery.failed", error_type=type(exc).__name__, error=str(exc),
             replayed_commands=0)
        raise
