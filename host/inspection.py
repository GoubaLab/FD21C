"""Board checks shared by the local UI and Python examples."""
from fd21c.cli import list_ports, selftest
from fd21c.client import Client
from fd21c.recovery import recover_link
from enumeration import Lesson
from fd21c.messages import t
import time

def ports():
    matches=[]
    for p in list_ports():
        ids=(p["vid"],p["pid"])
        name=p["port"]
        if ids==(0x1A86,0x5523) or (ids==(None,None) and name.startswith(("/dev/cu.wchusbserial","/dev/cu.usbserial"))):
            matches.append({"port":name,"known":ids==(0x1A86,0x5523)})
    return matches

def check(c):
    report=selftest(c)
    report['uid_tail']=c.uid().hex().upper()[-4:]
    report['session_baud']=c.transport.baud
    state=report['state']
    report['review']=bool(state['rx_errors'] or state['event_overflows'] or report['info']['firmware']!='0.8.0')
    return report

def run(action, port, stop, lang="zh"):
    if port not in [p["port"] for p in ports()]:
        raise ValueError(t("insp.port_changed", lang))
    if action=="recover":
        return recover_link(port)
    with Client.open(port) as c:
        if action=="check":
            return check(c)
        if action=="blink":
            for _ in range(3):
                c.leds(3)
                time.sleep(0.22)
                c.leds(1)
                time.sleep(0.22)
            return {"flashes":3}
        if action=="demo":
            if not selftest(c)["passed"]:
                raise RuntimeError(t("insp.selftest_failed_no_demo", lang))
            return Lesson(c, lang).run(stop)
        raise ValueError(t("insp.unknown_action", lang))
