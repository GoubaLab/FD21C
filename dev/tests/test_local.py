"""Loopback-only integration test. Does not open a board or start a browser."""
import sys,threading,json,urllib.request as u,urllib.error,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import start
class TestLocal(unittest.TestCase):
    def setUp(self):
        self.s=start.ThreadingHTTPServer(('127.0.0.1',0),start.Handler)
        self.url='http://127.0.0.1:'+str(self.s.server_port)
        self.t=threading.Thread(target=self.s.serve_forever,kwargs={'poll_interval':0.03},daemon=True)
        self.t.start()
    def tearDown(self):
        self.s.shutdown();self.s.server_close();self.t.join()
    def post(self,action,origin=None):
        r=u.Request(self.url+'/api',data=json.dumps({'action':action,'port':'MODEL'}).encode(),
                headers={'Content-Type':'application/json','Origin':origin or self.url,'X-Session':start.TOKEN})
        with u.urlopen(r,timeout=3) as stream:return json.load(stream)
    def test_local(self):
        for path in ['/','/flash/','/assets/map.svg','/home.js','/home.css','/flash/release.js','/flash/app.js','/flash/update-manifest.json','/flash/install-manifest.json']:
            with u.urlopen(self.url+path,timeout=3) as f:
                self.assertEqual(f.status,200)
                if path=='/':self.assertIn(start.TOKEN.encode(),f.read())
        for path in ['/../start.py','/%2e%2e/start.py','/dev/restore_factory.py','/flash/firmware/']:
            with self.assertRaises(urllib.error.HTTPError) as exc:u.urlopen(self.url+path)
            self.assertEqual(exc.exception.code,404)
    def test_restrict(self):
        with patch.object(start.inspection,'run') as io:
            for a,origin,code in [('check','https://untrusted.invalid',403),('write',None,400),('demo',None,400)]:
                with self.assertRaises(urllib.error.HTTPError) as e:self.post(a,origin)
                self.assertEqual(e.exception.code,code)
            io.assert_not_called()
    def test_buttons(self):
        with patch.object(start.inspection,'ports',return_value=[{'port':'MODEL','known':True}]),patch.object(start.inspection,'run',return_value={'passed':True}):
            self.assertEqual(self.post('ports')[0]['port'],'MODEL')
            self.assertTrue(self.post('check')['passed'])
if __name__=='__main__':unittest.main()
