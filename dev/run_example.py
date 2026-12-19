"""Run the bundled Facedancer bulk loopback on an explicitly chosen port."""
from pathlib import Path
import sys,argparse
base=Path(__file__).resolve().parent
sys.path.insert(0,str(base.parent/'host'))
from fd21c.runner import main
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--port',required=True)
    args=p.parse_args()
    sys.exit(main(['--port',args.port,str(base/'examples'/'bulk_loopback.py')]))
