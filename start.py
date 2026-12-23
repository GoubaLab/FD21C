"""FD21C portable launcher. Python 3.10+; no installer, no cloud."""
import sys
sys.dont_write_bytecode=True
if sys.version_info < (3,10):
    sys.exit("Python 3.10+ required. Use Python 3.11.")
import argparse, json, threading, webbrowser, secrets, hashlib
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parent
WEB=ROOT/'web'
WHEEL=ROOT/'dev/packages/pyserial-3.5-py2.py3-none-any.whl'
if not WHEEL.is_file() or hashlib.sha256(WHEEL.read_bytes()).hexdigest()!='c4451db6ba391ca6ca299fb3ec7bae67a5c55dde170964c7a14ceefec02f2cf0':
    sys.exit("pySerial wheel missing or changed. Extract the entire original ZIP again.")
sys.path[:0]=[str(ROOT/'host'),str(WHEEL)]
import inspection
from fd21c.messages import t

TYPES={'.html':'text/html; charset=utf-8','.svg':'image/svg+xml','.js':'text/javascript; charset=utf-8',
       '.css':'text/css; charset=utf-8','.json':'application/json','.bin':'application/octet-stream','.png':'image/png'}
FILES={'/'+f.relative_to(WEB).as_posix():f for f in WEB.rglob('*')
       if f.is_file() and f.resolve().is_relative_to(WEB) and f.suffix in TYPES}
TOKEN=secrets.token_urlsafe(28)
LOCK=threading.Lock()
STOP=threading.Event()
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def setup(self):
        super().setup()
        self.connection.settimeout(8)
    def send(self, code, data, typ='application/json; charset=utf-8'):
        payload=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',typ)
        self.send_header('Content-Length',str(len(payload)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(payload)
    def valid(self):
        return self.headers.get('Host')==f'127.0.0.1:{self.server.server_port}'
    def do_GET(self):
        if not self.valid(): return self.send(403,{})
        path=urlsplit(self.path).path
        if path in ('/','/flash/'): path+='index.html'
        p=FILES.get(path)
        if not p or not p.resolve().is_relative_to(WEB): return self.send(404,{})
        data=p.read_bytes()
        if path=='/index.html': data=data.replace(b'__SESSION__',TOKEN.encode())
        self.send(200,data,TYPES[p.suffix])
    def do_POST(self):
        if (not self.valid() or self.path!='/api' or
            self.headers.get('Origin')!='http://'+self.headers['Host'] or
            self.headers.get('X-Session')!=TOKEN or self.headers.get_content_type()!='application/json'):
            return self.send(403,{})
        lang='zh'
        try:
            n=int(self.headers['Content-Length'])
            if not 0<n<=1024: raise ValueError
            obj=json.loads(self.rfile.read(n))
            lang=obj.get('lang') if isinstance(obj,dict) and isinstance(obj.get('lang'),str) else 'zh'
            action=obj['action']
            port=obj.get('port','')
            if not isinstance(port,str) or action not in ('ports','stop','check','recover','blink','demo'):
                raise ValueError
        except (TypeError,KeyError,ValueError): return self.send(400,{'error':t('boot.bad_request',lang)})
        if action=='stop':
            STOP.set()
            return self.send(200,{'stopping':True})
        if not LOCK.acquire(False): return self.send(409,{'error':t('boot.busy',lang)})
        try:
            STOP.clear()
            if action=='ports': res=inspection.ports()
            elif action=='demo' and obj.get('authorized') is not True:
                return self.send(400,{'error':t('boot.confirm_host',lang)})
            else: res=inspection.run(action,port,STOP,lang)
        except Exception as e:
            return self.send(400,{'error':str(e)[:280]})
        finally: LOCK.release()
        self.send(200,res)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8712)
    parser.add_argument('--no-browser',action='store_true')
    args=parser.parse_args()
    try: server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    except OSError: sys.exit('Port unavailable. Close older window or try --port 8714.')
    url=f'http://127.0.0.1:{server.server_port}/'
    print("FD21C   "+url+"   |   Chrome / Edge   |   Ctrl+C to stop",flush=True)
    try:
        if not args.no_browser:
            threading.Timer(.4,webbrowser.open,(url,)).start()
        server.serve_forever()
    except KeyboardInterrupt:
        STOP.set()
        if LOCK.acquire(timeout=2): LOCK.release()
    finally: server.server_close()
if __name__=='__main__':
    if sys.argv[1:2]==['cli']:
        from fd21c.cli import main as cli
        sys.exit(cli(sys.argv[2:]))
    main()
