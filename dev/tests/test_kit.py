"""Pure Python tests. No serial port is opened."""
import json, hashlib, zlib, sys, unittest, struct, contextlib
from unittest.mock import Mock, patch
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'dev'),str(ROOT/'firmware/revc4.6/scripts')]
import start, inspection, enumeration, package_control_update, restore_factory
from fd21c.protocol import Frame, FrameParser, EventType, ProtocolError
from fd21c.client import Client, Event, Info, State

def setting(data, cid=4):
    return Event(EventType.SETUP,0,cid,struct.pack('<BBHHH',*data))

def stub():
    c=Mock()
    c.info.return_value=Info(1,'0.8.0',144000000,48000000,128,32,7,64,256,511,'RevC4.6')
    c.uid.return_value=bytes(range(12))
    c.state.return_value=State(36,5000,0,0,0,0,0,0,0,0)
    c.transport.baud=921600
    return c

class TestKit(unittest.TestCase):
    def test_pair(self):
        web=ROOT/'web/flash'
        records=[]
        for mode,sha in [('install','8f2aa03c1445b06d657afd69ba71c7905f4b0a8ea4bdbe4bfdd81b846a084c36'),
                         ('update','0ec5c330953a09886338f121d0d8703cd1aef7edd437aadff801af5905251b41')]:
            m=json.loads((web/f'{mode}-manifest.json').read_text())
            self.assertEqual(mode,m['role'])
            b=(web/m['filename']).read_bytes()
            self.assertEqual(hashlib.sha256(b).hexdigest(),sha)
            self.assertEqual(m['sha256'],sha)
            self.assertEqual(zlib.crc32(b),m['crc32'])
            self.assertEqual(len(b),m['size'])
            records.append(b)
        full,app=records
        self.assertEqual(package_control_update.combine(full[:7920],app),full)
        with self.assertRaises(ValueError):
            package_control_update.validate_install(full[:-1],full[:7920],app)
    def test_mask(self):
        c=stub();d=inspection.check(c)
        self.assertTrue(d['passed'])
        self.assertFalse(d['target_usb_tested'])
        self.assertEqual(d['uid_tail'],'0A0B')
        self.assertNotIn(bytes(range(12)).hex(),json.dumps(d).lower())
        self.assertEqual([len(call.args[0]) for call in c.ping.call_args_list],[0,13,256])
    def test_warn(self):
        c=stub();c.state.return_value=State(36,1,1,0,0,0,0,0,0,0)
        self.assertTrue(inspection.check(c)['review'])
    def test_clock_fault(self):
        c=stub();c.state.return_value=State(132,1,0,0,0,0,0,0,0,0)
        self.assertFalse(inspection.check(c)['passed'])
    def test_port_filter(self):
        ports=[{'vid':0x1a86,'pid':0x5523,'port':'COM4'},{'vid':1,'pid':2,'port':'COM3'}]
        with patch.object(inspection,'list_ports',return_value=ports),patch.object(Client,'open') as opened:
            self.assertEqual(inspection.ports(),[{'port':'COM4','known':True}])
            with self.assertRaises(ValueError):inspection.run('check','COM3',None)
            opened.assert_not_called()
    def test_packet(self):
        frame=Frame(0,14,1,payload=b'abc')
        enc=frame.encode()
        parser=FrameParser()
        self.assertEqual(parser.feed(enc[:-1]+bytes([enc[-1]^1])),[])
        self.assertEqual(parser.feed(enc),[frame])
    def test_truncated(self):
        c=stub();d=enumeration.Lesson(c)
        d.handle(setting((128,6,0x100,0,8)))
        c.write_endpoint.assert_called_once_with(0,enumeration.DEVICE[:8],control_id=4,final=True)
    def test_pending(self):
        c=stub();d=enumeration.Lesson(c)
        d.handle(setting((0,9,1,0,0)));self.assertFalse(d.configured)
        d.handle(Event(EventType.IN_COMPLETE,0,5,b''));self.assertFalse(d.configured)
        d.handle(Event(EventType.IN_COMPLETE,0,4,b''));self.assertTrue(d.configured)
        c.configure.assert_called_once_with(1,[],control_id=4)
    def test_no_vbus(self):
        c=stub()
        with self.assertRaises(RuntimeError):enumeration.Lesson(c).run(None)
        c.connect.assert_not_called()
    def test_cancel(self):
        with patch('builtins.input',return_value=''),patch.object(restore_factory,'WchIsp') as dev:
            import io
            with contextlib.redirect_stdout(io.StringIO()),self.assertRaises(SystemExit):
                restore_factory.main()
            dev.assert_not_called()
    def test_uid(self):
        t=Mock();t.request.return_value=b'\0'*12
        with self.assertRaises(ProtocolError):Client(t).uid()
    def test_multiple_rom(self):
        with patch.object(restore_factory.usb.core,'find',return_value=[Mock()]):
            with self.assertRaises(RuntimeError):restore_factory.WchIsp()
    def test_no_serve_source(self):
        self.assertNotIn('/start.py',start.FILES)
        self.assertEqual(len([s for s in start.FILES if s.endswith('.bin')]),2)
if __name__=='__main__': unittest.main()
