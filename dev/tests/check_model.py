"""Run a synthetic USB host against the native C firmware and Python controller."""
import tempfile, subprocess, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
FW=ROOT/'firmware/revc4.6'
sys.path[:0]=[str(ROOT),str(FW/'tests')]
import start,inspection
from fd21c.client import Client
from fd21c.protocol import EventType
from enumeration import Lesson, DEVICE, CONFIG
from unified_support import UnifiedModel,UnifiedSerial
def run():
    if not __debug__:raise RuntimeError("Run without -O")
    with tempfile.TemporaryDirectory() as tmp:
        so=Path(tmp)/'model.so'
        cc=['cc','-std=c11','-fPIC','-dynamiclib' if sys.platform=='darwin' else '-shared',
            '-DFD_IAP_APPLICATION=1','-DFD21C_TEST_UID=1','-DFD_UNIFIED_RUNTIME=1',
            '-DBOARD_UART_BAUD=115200','-Iinclude','-Itests']
        files=['src/'+n+'.c' for n in ('protocol','app','usb_core','legacy_maxusb','legacy_transport','unified_runtime')]
        subprocess.run(cc+files+['tests/unified_native_bridge.c','-o',str(so)],cwd=FW,check=True)
        m=UnifiedModel(so)
        m.power_on();m.io(115200)
        with Client.open('MODEL',serial_factory=lambda **kw:UnifiedSerial(m,**kw)) as c:
            r=inspection.check(c)
            assert r['passed'] and not r['review'] and r['uid_tail']=='8899',r
            c.leds(3);c.leds(1)
            print("PASS  C runtime / INFO, PING x3, state, synthetic UID and LED")
            ser=c.transport.serial
            d=Lesson(c)
            def drain():
                for _ in range(16):
                    e=c.event()
                    if e.type==EventType.NONE:return
                    d.handle(e)
                raise ValueError("Unexpected event sequence")
            c.connect();m.bridge_bus_reset();drain()
            def request(*args):
                ser.setup(*args);drain();return ser.packets[-1][1]
            assert request(128,6,256,0,8)==DEVICE[:8]
            assert request(0,5,4,0,0)==b'' and m.bridge_address()==4
            assert request(128,6,256,0,18)==DEVICE
            assert request(128,6,512,0,255)==CONFIG
            assert request(0,9,1,0,0)==b'' and m.bridge_configuration()==1 and d.configured
            assert request(128,8,0,0,1)==b'\x01'
            print("PASS  EP0 model / "+' -> '.join(d.trace))
            c.disconnect();assert not m.bridge_attached()
        print("PASS  detached and released (no hardware)")
if __name__=="__main__":run()
