# FD21C RevC4.6 protocol v1

v0.4+ boots with CONTROL UART at 115200 baud 8N1, selecting GoodFET or this native protocol at a complete frame boundary. Modern clients negotiate 921600; see [unified-protocol.md](unified-protocol.md). Host OS rtscts=False, initial dtr=False (deasserted), no automatic reset. MCU CTS reads CH341 RDY#; GPIO RTS drives TEN# as RX backpressure. Fields little-endian.

Frame: `46 44 | version:u8=1 | kind:u8 | seq:u16 | cmd:u8 | status:u8 | len:u16 | payload | crc:u16`.
Header10, payload max256, trailer2. CRC16-CCITT-FALSE(poly0x1021,init0xffff,no reflection/xorout) over version through payload, excluding sync. kind0=request,1=response; response echoes cmd+seq. No unsolicited native UART frames; poll GET_EVENT. AUTO mode emits GoodFET banners before a protocol is selected. The unified runtime drains entire declared frames, rejects bad CRC without payload scanning, and quarantines partial frames with gaps over1000ms until5s quiet. The standalone historical parser has100ms resync; it is not the unified runtime dispatch boundary. Do not automatically retry mutating commands after timeout.

Statuses:0 OK,1 INVALID,2 BUSY,3 UNSUPPORTED,4 STATE,5 OVERFLOW,6 CLOCK.

|cmd|name|request|response|
|---|---|---|---|
|01|INFO|empty|ASCII4 FD21, proto:u8, fw_major:u8,minor:u8,patch:u8,sysclk:u32,usbclk:u32,flash_kib:u16,ram_kib:u16,max_ep:u8=7,max_packet:u8=64,max_payload:u16=256,features:u32,pcb_ascii8 RevC4.6 followed by NUL|
|02|PING|any bytes|echo|
|03|STATE|empty|flags:u32,uptime_ms:u32,rx_errors:u32,event_overflows:u32,tx_busy_mask:u16,out_ready_mask:u16,configuration:u8,address:u8,event_count:u8,reserved:u8|
|10|CONNECT|ep0_mps:u8(8/16/32/64),speed:u8(1=FULL)|empty; desired attach retained; actual attach requires TARGET VBUS and CONTROL awake|
|11|DISCONNECT|empty|empty; detach/clear USB state|
|12|SET_ADDRESS|addr:u8,defer:u8|empty; deferred only confirms the current standard SET_ADDRESS pending value; immediate only confirms the already committed address|
|13|CONFIGURE|config:u8,count:u8, records=count*(ep_addr:u8,type:u8,mps:u16)|empty; atomic; ep1..7, type2 bulk(mps8/16/32/64) or3 interrupt(mps1..64); config0 requires count0|
|14|EP_WRITE|ep_number:u8,flags:u8,control_id:u16,data0..64|empty; one packet; BUSY if pending. flags bit0 last EP0 packet, all other bits0; nonzero ep requires flags0,id0|
|15|STALL|ep_addr:u8,control_id:u16|empty; EP0 current id required, stalls both EP0 directions|
|16|CLEAR_HALT|ep_addr:u8|empty; nonzero direction resets DATA0|
|17|RESET_STATE|empty|empty; address/config/endpoints cleared, no new RESET event|
|18|UID|empty|12 bytes, read-only MCU identity (v0.8.0 IAP)|
|20|GET_EVENT|empty|event_type:u8,ep_number:u8,control_id:u16,data; no event=4zero bytes|
|30|LEDS|mask:u8(bit0PWR,bit1ACT)|empty; CONTROL suspend overrides LEDs off|
|31|LINK_OPEN|nonce:u32(nonzero),baud:u32(115200/921600; v0.5 bit8 also1500000/2000000)|echo8; detach/reset session, drain old-rate ACK then switch, await CONFIRM|
|32|LINK_CONFIRM|nonce:u32|echo4; must match pending nonce within1000ms of UART switch|
|33|LINK_RELEASE|nonce:u32|echo4; detach/reset session, drain ACK then return AUTO115200|

INFO feature bits0 USB_FS,1 CONTROL_FORWARD,2 BULK,3 INTERRUPT,4 HARDWARE_VBUS_GATE,5 REAL_IN_NAK,6 CONFIGURATION_GUARD,7 UNIFIED_LINK,8 FAST_UART (v0.5, explicit1.5M/2M session support; physical driver validation still required). No host/high-speed/iso claims.
STATE flags bits0 TARGET_PRESENT,1 USB_ATTACHED,2 CONTROL_CONFIGURED,3 CONTROL_SLEEP,4 USB_SUSPEND,5 CLOCK_OK,6 DESIRED_ATTACH,7 FAULT. Busy/ready masks indexed endpoint number.

Events:1 BUS_RESET,2 SETUP(data8),3 OUT_PACKET(data0..64),4 IN_COMPLETE,5 SUSPEND,6 RESUME,7 VBUS_CHANGE(data0/1),8 ERROR(fault byte),9 IN_NAK(ep1..7,empty payload). New SETUP increments uint16 control_id, cancels previous EP0 work/halts and sets DATA1. Bus reset clears queued stale events and increments generation. EP0 writes/stalls require current control_id. Other endpoints use id0.

OUT packets NAK further data until GET_EVENT copies the packet into its response; then rearm OUT. EP0 completed OUT data remains NAK until host status IN. Backend assembles control OUT until wLength or short packet before handle_request. EP0 status OUT after a final IN is consumed by firmware, not delivered as a new application request.

Backend splits IN responses to MPS chunks. Last EP0 flag arms OUT status after last IN ACK. If returned length<wLength and multiple of MPS, send final ZLP. Zero-byte IN is a real packet. Zero-length control OUT is acknowledged with a last-marked EP0 ZLP. For valid standard SET_ADDRESS firmware notes the setup address and commits it ONLY after the backend's EP0 status IN is ACKed; subsequent SET_ADDRESS is idempotent. This avoids UART latency between status ACK and address adoption.

GET_EVENT never fabricates observed IN-NAK events. Feature bit5 advertises event9 sourced from USBFS DEV_NAK/IS_NAK hardware status. Each endpoint reports its first NAK until a packet is queued/completed or endpoints are reconfigured; repeated empty polling does not flood UART. Nonzero IN completion allows Facedancer buffer-empty callback. Event overflow detaches TARGET rather than overwriting a pending setup/packet; expose fault/counter. VBUS loss clears stale transfers. CONTROL suspend detaches TARGET, switches LEDs off and enters STOP; wake restores clocks. Command silence5s detaches TARGET. Actual suspend current needs hardware measurement.

All host waits are bounded. Timeout means last-command delivery uncertain: disconnect/reconnect/re-enumerate, not blind write retry. Transport is UART-limited, not USB line-rate or arbitrary malformed bus signaling. This specification is the shared source for firmware and Python backend; changes must update both and tests.

SET_ADDRESS does not directly write an arbitrary address: defer=1 must match the active valid standard SET_ADDRESS request; defer=0 must equal the already committed address. Otherwise return STATE. This prevents a delayed UART command from undoing a newer USB reset/control transaction. In SETUP with wLength=0, direction is ignored and the device sends an IN status ZLP. HSE failure uses HSI8MHz and diagnostic UART115200; modern sessions normally negotiate921600; diagnostic sessions negotiate115200.

CONFIGURATION_GUARD (INFO bit6): CONFIGURE may use `config:u8,count:u8,control_id:u16,records...` (4+4*count bytes), while the original 2+4*count form is an explicit unguarded diagnostic API. At the ACK of a valid standard SET_CONFIGURATION status IN, firmware records a completed ticket (control_id,value). The guarded command must match this ticket and value. Ordinary subsequent SETUP packets do not invalidate it; bus reset/detach/RESET_STATE clear it, and a later SET_CONFIGURATION status ACK replaces it. The Facedancer backend uses the guarded form for standard configuration requests, preventing late UART configuration from resurrecting an old configuration after bus reset.
