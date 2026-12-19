"""Local, masked JSON, no writes to flash. Use --demo without a board."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import start,inspection
from fd21c.client import Client

def summary(data):
    return {'board':data['info']['pcb'],'firmware':data['info']['firmware'],
            'clocks_Hz':[data['info']['sysclk_hz'],data['info']['usbclk_hz']],
            'uid_tail':data['uid_tail'],'passed':data['passed'],'review':data['review'],
            'target_usb_tested':False}
def main():
    ap=argparse.ArgumentParser()
    group=ap.add_mutually_exclusive_group(required=True)
    group.add_argument('--port');group.add_argument('--demo',action='store_true')
    args=ap.parse_args()
    if args.demo:
        row={'simulated':True,'board':'RevC4.6','firmware':'0.8.0','clocks_Hz':[144000000,48000000],
             'uid_tail':'DEMO','passed':True,'review':False,'target_usb_tested':False}
    else:
        if args.port not in [p['port'] for p in inspection.ports()]:
            ap.error('Select an explicit CONTROL port from the launcher.')
        with Client.open(args.port) as c:
            row={'simulated':False,**summary(inspection.check(c))}
    print(json.dumps(row,ensure_ascii=False,indent=2))
    return int(not row['passed'] or row['review'])
if __name__=='__main__':sys.exit(main())
