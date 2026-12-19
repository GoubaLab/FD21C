#include "usb_core.h"
#include "usb_hw.h"
#include "board.h"
#include <string.h>

typedef struct {
    bool in_enabled, out_enabled, tx_busy, out_waiting, in_halt, out_halt;
    uint16_t in_mps, out_mps;
} endpoint_t;
enum control_phase { CTRL_IDLE, CTRL_IN_DATA, CTRL_IN_STATUS, CTRL_OUT_DATA,
                     CTRL_OUT_DONE, CTRL_OUT_STATUS, CTRL_HALTED };
static struct {
    endpoint_t ep[8];
    usb_event_t events[USB_EVENT_CAPACITY];
    uint8_t head, count, ep0_mps, configuration, address, pending_address;
    uint16_t control_id, remaining, completed_config_id;
    uint8_t pending_config_value, completed_config_value;
    enum control_phase phase;
    uint32_t overflows;
    bool vbus, awake, clock_ok, attached, desired, suspended, fault;
    bool address_pending, tx_last, config_pending, completed_config_valid;
} state;

static void clear_transfers(void)
{
    memset(state.ep,0,sizeof(state.ep));
    state.ep[0].in_enabled=state.ep[0].out_enabled=true;
    state.ep[0].in_mps=state.ep[0].out_mps=state.ep0_mps;
    state.configuration=state.address=0;
    state.address_pending=state.tx_last=false;
    state.config_pending=state.completed_config_valid=false;
    state.phase=CTRL_IDLE;
    state.suspended=false;
    ++state.control_id;
}
static void detach(void)
{
    if (state.attached) usb_hw_attach(false);
    state.attached=false;
    state.head=state.count=0;
    clear_transfers();
}
static void enqueue(uint8_t type, uint8_t ep, uint16_t id, const uint8_t *data, uint16_t length)
{
    if (state.count==USB_EVENT_CAPACITY) {
        ++state.overflows;
        state.fault=true;
        detach();
        /* Keep an explicit error even though the failed USB transfer was discarded. */
        type=USB_EV_ERROR; ep=0; id=0; length=1;
        static const uint8_t overflow_code=1;
        data=&overflow_code;
    }
    usb_event_t *e=&state.events[(state.head+state.count)%USB_EVENT_CAPACITY];
    e->type=type; e->ep=ep; e->control_id=id; e->length=length;
    if (length) memcpy(e->data,data,length);
    ++state.count;
}
static void prune_transfer_events(bool ep0)
{
    uint8_t kept=0;
    for (uint8_t i=0;i<state.count;++i) {
        usb_event_t *e=&state.events[(state.head+i)%USB_EVENT_CAPACITY];
        bool transfer=e->type==USB_EV_SETUP || e->type==USB_EV_OUT || e->type==USB_EV_IN_COMPLETE || e->type==USB_EV_IN_NAK;
        if (transfer && ((e->ep==0)==ep0)) continue;
        state.events[(state.head+kept)%USB_EVENT_CAPACITY]=*e;
        ++kept;
    }
    state.count=kept;
}
static void prune_in_events(uint8_t ep)
{
    uint8_t kept=0;
    for (uint8_t i=0;i<state.count;++i) {
        usb_event_t *e=&state.events[(state.head+i)%USB_EVENT_CAPACITY];
        if (e->ep==ep && (e->type==USB_EV_IN_COMPLETE || e->type==USB_EV_IN_NAK)) continue;
        state.events[(state.head+kept)%USB_EVENT_CAPACITY]=*e;
        ++kept;
    }
    state.count=kept;
}
static void reconcile(void)
{
    bool attach=state.desired && state.vbus && state.awake && state.clock_ok && !state.fault;
    if (attach==state.attached) return;
    if (!attach) { detach(); return; }
    clear_transfers();
    usb_hw_reset(state.ep0_mps);
    usb_hw_attach(true);
    state.attached=true;
}
void usb_core_init(void)
{
    memset(&state,0,sizeof(state));
    state.ep0_mps=64;
    state.clock_ok=board_clock_ok();
    clear_transfers();
    if (state.clock_ok) usb_hw_init();
}
void usb_core_poll(bool vbus, bool control_awake, bool clock_ok)
{
    uint32_t key=board_irq_save();
    bool vbus_changed=vbus!=state.vbus;
    if (clock_ok && !state.clock_ok) usb_hw_init();
    state.vbus=vbus; state.awake=control_awake; state.clock_ok=clock_ok;
    reconcile();
    if (vbus_changed) { uint8_t value=vbus; enqueue(USB_EV_VBUS,0,0,&value,1); }
    board_irq_restore(key);
}
enum fd_status usb_core_connect(uint8_t mps, uint8_t speed)
{
    if (mps!=8 && mps!=16 && mps!=32 && mps!=64) return FD_INVALID;
    if (speed!=1) return FD_UNSUPPORTED;
    uint32_t key=board_irq_save();
    if (!state.clock_ok) { board_irq_restore(key); return FD_CLOCK; }
    detach();
    state.ep0_mps=mps; state.desired=true; state.fault=false;
    reconcile();
    board_irq_restore(key);
    return FD_OK;
}
void usb_core_disconnect(void)
{
    uint32_t key=board_irq_save();
    state.desired=false; detach();
    board_irq_restore(key);
}
void usb_core_reset_state(void)
{
    uint32_t key=board_irq_save();
    clear_transfers();
    state.head=state.count=0;
    if (state.attached) usb_hw_reset(state.ep0_mps);
    board_irq_restore(key);
}
void usb_core_bus_reset(void)
{
    if (!state.attached) return;
    state.head=state.count=0;
    clear_transfers();
    usb_hw_reset(state.ep0_mps);
    enqueue(USB_EV_RESET,0,state.control_id,0,0);
}
void usb_core_setup_received(const uint8_t setup[8])
{
    if (!state.attached) return;
    prune_transfer_events(true);
    ++state.control_id;
    endpoint_t *ep=&state.ep[0];
    ep->tx_busy=ep->out_waiting=ep->in_halt=ep->out_halt=false;
    state.tx_last=state.address_pending=state.config_pending=false;
    state.remaining=fd_get16(setup+6);
    if (!state.remaining) state.phase=CTRL_OUT_DONE;
    else state.phase=(setup[0]&0x80u) ? CTRL_IN_DATA : CTRL_OUT_DATA;
    /* A valid standard request is applied only at the status-stage ACK. */
    if (setup[0]==0 && setup[1]==5 && fd_get16(setup+2)<128 &&
        fd_get16(setup+4)==0 && state.remaining==0) {
        state.address_pending=true;
        state.pending_address=setup[2];
    }
    if (setup[0]==0 && setup[1]==9 && fd_get16(setup+2)<=255 &&
        fd_get16(setup+4)==0 && state.remaining==0) {
        state.config_pending=true;
        state.pending_config_value=setup[2];
    }
    enqueue(USB_EV_SETUP,0,state.control_id,setup,8);
    if (state.attached) usb_hw_rx_arm(0,state.phase==CTRL_OUT_DATA);
}
static void halt_control(void)
{
    usb_hw_stall(0,true); usb_hw_stall(0x80,true);
    state.ep[0].in_halt=state.ep[0].out_halt=true;
    state.ep[0].tx_busy=false;
    state.phase=CTRL_HALTED;
    state.address_pending=state.config_pending=false;
}
void usb_core_out_received(uint8_t ep, const uint8_t *data, uint16_t length)
{
    if (!state.attached || ep>7) return;
    endpoint_t *p=&state.ep[ep];
    if (!p->out_enabled || p->out_halt || p->out_waiting) return;
    if (length>p->out_mps) {
        if (ep==0) halt_control();
        else { p->out_halt=true; usb_hw_stall(ep,true); }
        return;
    }
    if (ep==0) {
        if (state.phase==CTRL_IN_STATUS && length==0) {
            state.phase=CTRL_IDLE;
            return; /* USB status handshake, not application OUT data. */
        }
        if (state.phase!=CTRL_OUT_DATA || length>state.remaining) { halt_control(); return; }
        state.remaining=(uint16_t)(state.remaining-length);
        if (!state.remaining || length<p->out_mps) state.phase=CTRL_OUT_DONE;
    }
    p->out_waiting=true;
    enqueue(USB_EV_OUT,ep,ep ? 0 : state.control_id,data,length);
}
void usb_core_in_complete(uint8_t ep)
{
    if (!state.attached || ep>7 || !state.ep[ep].tx_busy) return;
    state.ep[ep].tx_busy=false;
    if (ep==0) {
        if (state.phase==CTRL_OUT_STATUS) {
            if (state.address_pending) {
                state.address=state.pending_address;
                usb_hw_set_address(state.address);
                state.address_pending=false;
            }
            if (state.config_pending) {
                state.completed_config_valid=true;
                state.completed_config_id=state.control_id;
                state.completed_config_value=state.pending_config_value;
                state.config_pending=false;
            }
            state.phase=CTRL_IDLE;
        } else if (state.phase==CTRL_IN_DATA && state.tx_last) {
            state.phase=CTRL_IN_STATUS;
            usb_hw_rx_arm(0,true);
        }
    }
    enqueue(USB_EV_IN_COMPLETE,ep,ep ? 0 : state.control_id,0,0);
}
void usb_core_in_nak(uint8_t ep)
{
    if (state.attached && ep>0 && ep<=7 && state.ep[ep].in_enabled &&
        !state.ep[ep].tx_busy && !state.ep[ep].in_halt && !state.suspended)
        enqueue(USB_EV_IN_NAK,ep,0,0,0);
}
void usb_core_suspend(bool suspended)
{
    if (!state.attached || state.suspended==suspended) return;
    state.suspended=suspended;
    enqueue(suspended ? USB_EV_SUSPEND : USB_EV_RESUME,0,0,0,0);
}
enum fd_status usb_core_set_address(uint8_t address, bool defer)
{
    if (address>127) return FD_INVALID;
    uint32_t key=board_irq_save();
    enum fd_status status=FD_OK;
    if (!state.attached) status=FD_STATE;
    else if (defer) {
        if (!state.address_pending || state.pending_address!=address ||
            (state.phase!=CTRL_OUT_DONE && state.phase!=CTRL_OUT_STATUS)) status=FD_STATE;
    } else if (state.address!=address) status=FD_STATE;
    board_irq_restore(key);
    return status;
}
enum fd_status usb_core_configure(const uint8_t *payload, size_t length)
{
    if (length<2 || (!payload[0] && payload[1])) return FD_INVALID;
    size_t base;
    if (length==2u+4u*payload[1]) base=2;
    else if (length==4u+4u*payload[1]) base=4;
    else return FD_INVALID;
    uint16_t seen_in=0, seen_out=0;
    for (uint8_t n=0;n<payload[1];++n) {
        const uint8_t *r=payload+base+4u*n;
        uint8_t ep=r[0]&15u;
        if (!ep || ep>7 || (r[0]&0x70) || !fd_get16(r+2) || fd_get16(r+2)>64) return FD_INVALID;
        if (r[1]!=2 && r[1]!=3) return FD_UNSUPPORTED;
        uint16_t mps=fd_get16(r+2);
        if (r[1]==2 && mps!=8 && mps!=16 && mps!=32 && mps!=64) return FD_INVALID;
        uint16_t *seen=(r[0]&0x80) ? &seen_in : &seen_out;
        if (*seen&(1u<<ep)) return FD_INVALID;
        *seen|=(uint16_t)(1u<<ep);
    }
    uint32_t key=board_irq_save();
    if (!state.attached || (base==4 && (!state.completed_config_valid ||
        state.completed_config_id!=fd_get16(payload+2) ||
        state.completed_config_value!=payload[0]))) {
        board_irq_restore(key); return FD_STATE;
    }
    prune_transfer_events(false);
    memset(state.ep+1,0,sizeof(state.ep)-sizeof(state.ep[0]));
    usb_hw_clear_endpoints();
    state.configuration=payload[0];
    for (uint8_t n=0;n<payload[1];++n) {
        const uint8_t *r=payload+base+4u*n;
        endpoint_t *ep=&state.ep[r[0]&15u];
        uint16_t mps=fd_get16(r+2);
        if (r[0]&0x80) { ep->in_enabled=true; ep->in_mps=mps; }
        else { ep->out_enabled=true; ep->out_mps=mps; }
        usb_hw_config_endpoint(r[0],r[1],mps);
    }
    for (uint8_t ep=1;ep<=7;++ep)
        if (state.ep[ep].out_enabled) usb_hw_rx_arm(ep,true);
    board_irq_restore(key);
    return FD_OK;
}
enum fd_status usb_core_write(uint8_t ep, uint8_t flags, uint16_t id, const uint8_t *data, uint16_t length)
{
    if (ep>7 || flags>1 || (ep && (flags || id))) return FD_INVALID;
    uint32_t key=board_irq_save();
    endpoint_t *p=&state.ep[ep];
    enum fd_status status=FD_OK;
    if (!state.attached || !p->in_enabled || p->in_halt || (ep==0 && id!=state.control_id)) status=FD_STATE;
    else if (state.suspended || p->tx_busy) status=FD_BUSY;
    else if (length>p->in_mps) status=FD_INVALID;
    else if (ep==0) {
        if (state.phase==CTRL_IN_DATA) {
            if (length>state.remaining || (!flags && length<p->in_mps)) status=FD_INVALID;
            else state.remaining=(uint16_t)(state.remaining-length);
        } else if (state.phase==CTRL_OUT_DONE && !p->out_waiting) {
            if (length || !flags) status=FD_INVALID;
            else state.phase=CTRL_OUT_STATUS;
        } else status=FD_STATE;
        if (status==FD_OK) state.tx_last=(flags&1u)!=0;
    }
    if (status==FD_OK) { p->tx_busy=true; usb_hw_send(ep,data,length); }
    board_irq_restore(key);
    return status;
}
enum fd_status usb_core_stall(uint8_t address, uint16_t id)
{
    uint8_t ep=address&15u;
    if (ep>7 || (address&0x70)) return FD_INVALID;
    uint32_t key=board_irq_save();
    enum fd_status status=FD_OK;
    endpoint_t *p=&state.ep[ep];
    if (!state.attached || (ep==0 && id!=state.control_id) || (ep && id)) status=FD_STATE;
    else if (!ep) halt_control();
    else if (address&0x80) {
        if (!p->in_enabled) status=FD_STATE;
        else { p->in_halt=true; p->tx_busy=false; prune_in_events(ep); usb_hw_stall(address,true); }
    } else {
        if (!p->out_enabled) status=FD_STATE;
        else { p->out_halt=true; usb_hw_stall(address,true); }
    }
    board_irq_restore(key);
    return status;
}
enum fd_status usb_core_clear_halt(uint8_t address)
{
    uint8_t ep=address&15u;
    if (!ep || ep>7 || (address&0x70)) return FD_INVALID;
    uint32_t key=board_irq_save();
    endpoint_t *p=&state.ep[ep];
    enum fd_status status=FD_OK;
    if (!state.attached || ((address&0x80) ? !p->in_enabled : !p->out_enabled)) status=FD_STATE;
    else {
        usb_hw_stall(address,false);
        if (address&0x80) p->in_halt=false;
        else { p->out_halt=false; usb_hw_rx_arm(ep,!p->out_waiting); }
    }
    board_irq_restore(key);
    return status;
}
static void release_out_locked(uint8_t ep)
{
    endpoint_t *p=&state.ep[ep];
    p->out_waiting=false;
    if (state.attached && !p->out_halt && (ep || state.phase==CTRL_OUT_DATA))
        usb_hw_rx_arm(ep,true);
}
static bool get_event(usb_event_t *event, bool release_out)
{
    uint32_t key=board_irq_save();
    if (!state.count) { memset(event,0,sizeof(*event)); board_irq_restore(key); return false; }
    *event=state.events[state.head];
    state.head=(uint8_t)((state.head+1)%USB_EVENT_CAPACITY);
    --state.count;
    if (release_out && event->type==USB_EV_OUT &&
        (event->ep || event->control_id==state.control_id)) release_out_locked(event->ep);
    board_irq_restore(key);
    return true;
}
bool usb_core_get_event(usb_event_t *event) { return get_event(event,true); }
bool usb_core_get_event_held(usb_event_t *event) { return get_event(event,false); }
enum fd_status usb_core_release_out(uint8_t ep, uint16_t control_id)
{
    if (ep>7 || (ep && control_id)) return FD_INVALID;
    uint32_t key=board_irq_save();
    enum fd_status result=FD_STATE;
    if (state.attached && state.ep[ep].out_waiting &&
        (ep || control_id==state.control_id)) {
        release_out_locked(ep);
        result=FD_OK;
    }
    board_irq_restore(key);
    return result;
}
void usb_core_snapshot(usb_snapshot_t *s)
{
    uint32_t key=board_irq_save();
    memset(s,0,sizeof(*s));
    s->flags=(state.vbus?1u:0u) | (state.attached?2u:0u) | (state.suspended?16u:0u) |
             (state.clock_ok?32u:0u) | (state.desired?64u:0u) | (state.fault?128u:0u);
    s->overflows=state.overflows;
    for (unsigned ep=0;ep<8;++ep) {
        if (state.ep[ep].tx_busy) s->tx_busy|=(uint16_t)(1u<<ep);
        if (state.ep[ep].out_waiting) s->out_ready|=(uint16_t)(1u<<ep);
    }
    s->configuration=state.configuration; s->address=state.address; s->event_count=state.count;
    board_irq_restore(key);
}
enum fd_status usb_core_rearm_in_nak(uint8_t ep)
{
    if (!ep || ep>7) return FD_INVALID;
    uint32_t key=board_irq_save();
    enum fd_status result=FD_OK;
    if (!state.attached || !state.ep[ep].in_enabled || state.ep[ep].in_halt) result=FD_STATE;
    else if (state.suspended || state.ep[ep].tx_busy) result=FD_BUSY;
    else usb_hw_rearm_in_nak(ep);
    board_irq_restore(key);
    return result;
}
