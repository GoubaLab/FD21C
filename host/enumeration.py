"""A 20 s, control-only USB teaching device. No HID, disk or data endpoints."""
import struct
import time
from fd21c.protocol import EventType
from fd21c.messages import t as msg  # `t` is used locally for event type in handle()

# Same development-only VID/PID as the bundled Facedancer loopback example.
DEVICE = bytes.fromhex("12 01 00 02 00 00 00 40 09 12 01 00 00 01 01 02 00 01")
CONFIG = bytes.fromhex("09 02 12 00 01 01 00 C0 01 09 04 00 00 00 FF 00 00 00")

def string(text):
    data = text.encode("utf-16le")
    return bytes((len(data)+2,3)) + data

ITEMS = {0x0100: DEVICE, 0x0200: CONFIG, 0x0300: bytes.fromhex("04 03 09 04"),
         0x0301: string("FD21C Lab"), 0x0302: string("FD21C Enumeration")}

class Lesson:
    def __init__(self, client, lang="zh"):
        self.c = client
        self.lang = lang
        self.trace = []
        self.configured = False
        self.pending = None
        self.value = 0

    def record(self, value):
        if len(self.trace)<32:
            self.trace.append(value)

    def handle(self, ev):
        t, cid = ev.type, ev.control_id
        if t == EventType.BUS_RESET:
            self.pending, self.value = None, 0
            self.record("BUS_RESET")
        elif t == EventType.IN_COMPLETE and ev.endpoint == 0 and self.pending is not None:
            old, config = self.pending
            if cid == old:
                self.c.configure(config, [], control_id=cid)
                self.value, self.pending = config, None
                self.configured |= config == 1
                self.record("CONFIGURATION = "+str(config))
        elif t == EventType.ERROR or (t == EventType.VBUS_CHANGE and ev.data == b'\x00'):
            raise RuntimeError(msg("enum.target_lost", self.lang))
        elif t == EventType.SETUP:
            self.pending = None
            bm, req, value, index, length = struct.unpack("<BBHHH", ev.data)
            reply = None
            if (bm,req)==(128,6) and value in ITEMS and length:
                reply = ITEMS[value][:length]
                self.record("GET_DESCRIPTOR "+{1:"DEVICE",2:"CONFIG",3:"STRING"}[value >> 8])
            elif (bm,req,index,length)==(0,5,0,0) and value < 128:
                self.record("SET_ADDRESS")
                # The device core applies the address only at the status-stage ACK.
                reply = b""
            elif (bm,req,index,length)==(0,9,0,0) and value in (0,1):
                self.record("SET_CONFIGURATION")
                self.pending = cid,value
                reply = b""
            elif (bm,req,value,index,length)==(128,8,0,0,1):
                reply = bytes([self.value])
            elif bm in (128,129,130) and (req,value,length)==(0,0,2) and (index==0 or (bm==130 and index==128)):
                reply = bytes([int(bm==128),0])
            elif (bm,req,value,index,length)==(129,10,0,0,1) and self.value:
                reply = b'\0'
            elif (bm,req,value,index,length)==(1,11,0,0,0) and self.value:
                reply = b''
            if reply is None:
                self.c.stall(0,control_id=cid)
            else:
                self.c.write_endpoint(0,reply,control_id=cid,final=True)

    def run(self, stop, duration=20):
        if not self.c.state().flags & 1:
            raise RuntimeError(msg("enum.no_vbus", self.lang))
        self.c.connect()
        try:
            deadline = time.monotonic()+duration
            while time.monotonic()<deadline and not stop.is_set():
                ev=self.c.event()
                if ev.type == EventType.NONE:
                    time.sleep(0.002)
                else:
                    self.handle(ev)
        finally:
            if not self.c.transport.poisoned:
                self.c.disconnect()
        return {"configuration_seen":self.configured, "stopped":stop.is_set(), "events":self.trace}
