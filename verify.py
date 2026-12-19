"""Offline package integrity check. Reads only paths in SHA256SUMS.txt."""
import hashlib, sys
from pathlib import Path
BASE=Path(__file__).resolve().parent
def main():
    errors=0
    seen=set()
    for line in (BASE/'SHA256SUMS.txt').read_text(encoding='utf-8').splitlines():
        digest,rel=line.split('  ',1)
        path=(BASE/rel).resolve()
        if (not path.is_relative_to(BASE) or rel in seen or not path.is_file()
                or hashlib.sha256(path.read_bytes()).hexdigest()!=digest):
            print('CHECK:',rel);errors+=1
        seen.add(rel)
    print('OK' if seen and not errors else 'FAILED',len(seen)-errors,'/',len(seen))
    return int(bool(errors) or not seen)
if __name__=='__main__':sys.exit(main())
