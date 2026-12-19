#include "legacy_maxusb.h"
#include "usb_core.h"
#include "board.h"
#include <string.h>

/* MAX3421E datasheet Rev.4 table 1 and SPI command-byte semantics. The
 * endpoint FIFOs are bounded; native USB events remain owned by this adapter. */
enum {
    R_EP0FIFO=0, R_EP1FIFO=1, R_EP2FIFO=2, R_EP3FIFO=3, R_SUDFIFO=4,
    R_EP0BC=5, R_EP1BC=6, R_EP2BC=7, R_EP3BC=8, R_EPSTALLS=9,
    R_CLRTOGS=10, R_EPIRQ=11, R_EPIEN=12, R_USBIRQ=13, R_USBIEN=14,
    R_USBCTL=15, R_CPUCTL=16, R_PINCTL=17, R_REVISION=18, R_FNADDR=19,
    R_MODE=27
};
enum { IRQ_IN0=1, IRQ_OUT0=2, IRQ_OUT1=4, IRQ_IN2=8, IRQ_IN3=16, IRQ_SETUP=32 };
enum { USB_OSCOK=1, USB_ACTIVITY=4, USB_RESET=8, USB_SUSPEND=16,
       USB_NOVBUS=32, USB_VBUS=64, USB_RESET_DONE=128 };
enum { CTL_CONNECT=8, CTL_POWERDOWN=16, CTL_RESET=32 };
#define FIFO_SIZE 64u
#define TX_DEPTH 2u

typedef struct { uint16_t id; uint8_t length, flags; bool submitted; uint8_t data[64]; } packet_t;
typedef struct {
    uint8_t staging[64], used, head, count;
    packet_t packets[TX_DEPTH];
} tx_fifo_t;
typedef struct { uint8_t data[64], length, position; uint16_t id; bool valid; } rx_fifo_t;
static struct {
    uint8_t regs[32], setup[8], claimed_setup[8], setup_position;
    uint16_t setup_id, claimed_id, in_remaining, pending_configuration_id;
    uint8_t pending_configuration_value, configured;
    bool setup_valid, claimed_valid, ack_requested, status_queued, configuration_pending, fault;
    tx_fifo_t tx[4];
    rx_fifo_t out[2];
} maxusb;

static uint8_t next_register(uint8_t reg)
{
    return (reg<5 || reg==20 || reg==31) ? reg : (uint8_t)(reg+1);
}
static uint8_t capacity(uint8_t ep) { return ep==2 ? TX_DEPTH : 1; }
static bool current_control(void)
{
    return maxusb.claimed_valid && maxusb.setup_valid && maxusb.claimed_id==maxusb.setup_id;
}
static bool control_has_in_data(void)
{
    return (maxusb.claimed_setup[0]&0x80u) && fd_get16(maxusb.claimed_setup+6)!=0;
}
static void clear_endpoint(uint8_t ep) { memset(&maxusb.tx[ep],0,sizeof(maxusb.tx[ep])); }
static void clear_control(void)
{
    clear_endpoint(0);
    memset(&maxusb.out[0],0,sizeof(maxusb.out[0]));
    maxusb.ack_requested=maxusb.status_queued=false;
    maxusb.regs[R_EPSTALLS]&=(uint8_t)~0x63u;
    maxusb.regs[R_EPIRQ]&=(uint8_t)~(IRQ_SETUP|IRQ_OUT0);
    maxusb.regs[R_PINCTL]&=(uint8_t)~0x20u;
    maxusb.regs[R_EP0BC]=0;
}
static void clear_transfers(void)
{
    memset(maxusb.tx,0,sizeof(maxusb.tx));
    memset(maxusb.out,0,sizeof(maxusb.out));
    maxusb.setup_valid=maxusb.claimed_valid=maxusb.ack_requested=maxusb.status_queued=false;
    maxusb.configuration_pending=false;
    maxusb.setup_position=maxusb.configured=0;
    maxusb.regs[R_EPSTALLS]=maxusb.regs[R_CLRTOGS]=0;
    maxusb.regs[R_EPIRQ]=0;
    maxusb.regs[R_PINCTL]&=0x1fu;
    memset(maxusb.regs+R_EP0BC,0,4);
}
void legacy_maxusb_reset(void)
{
    usb_core_disconnect();
    memset(&maxusb,0,sizeof(maxusb));
    maxusb.regs[R_REVISION]=0x13; /* Virtual MAX3421E-compatible revision. */
    maxusb.regs[R_USBIRQ]=board_clock_ok() ? USB_OSCOK : 0;
}
void legacy_maxusb_init(void) { legacy_maxusb_reset(); }

static uint8_t endpoint_irq(void)
{
    uint8_t value=maxusb.regs[R_EPIRQ];
    if (maxusb.tx[0].count<capacity(0)) value|=IRQ_IN0;
    if (maxusb.tx[2].count<capacity(2)) value|=IRQ_IN2;
    if (maxusb.tx[3].count<capacity(3)) value|=IRQ_IN3;
    return value;
}
static uint8_t command_status(void)
{
    return (uint8_t)(endpoint_irq() | ((maxusb.regs[R_USBIRQ]&USB_SUSPEND)<<3)
                    | ((maxusb.regs[R_USBIRQ]&USB_RESET)<<3));
}
static void release_out(uint8_t ep)
{
    rx_fifo_t *out=&maxusb.out[ep];
    if (out->valid) {
        /* An intervening SETUP/reset may already have invalidated the packet. */
        (void)usb_core_release_out(ep,ep ? 0 : out->id);
        out->valid=false;
        out->position=out->length=0;
    }
    maxusb.regs[R_EPIRQ]&=(uint8_t)~(ep ? IRQ_OUT1 : IRQ_OUT0);
}
static void queue_packet(uint8_t ep, uint8_t length, uint8_t flags, uint16_t id)
{
    tx_fifo_t *fifo=&maxusb.tx[ep];
    packet_t *p=&fifo->packets[(fifo->head+fifo->count)%TX_DEPTH];
    p->id=id; p->length=length; p->flags=flags; p->submitted=false;
    if (length) memcpy(p->data,fifo->staging,length);
    fifo->used=0;
    ++fifo->count;
    if (ep==2) maxusb.regs[R_PINCTL]&=(uint8_t)~0x40u;
    if (ep==3) maxusb.regs[R_PINCTL]&=(uint8_t)~0x80u;
}
static void note_configuration_status(void)
{
    if (maxusb.claimed_setup[0]==0 && maxusb.claimed_setup[1]==9 &&
        fd_get16(maxusb.claimed_setup+2)<=255 && !fd_get16(maxusb.claimed_setup+4) &&
        !fd_get16(maxusb.claimed_setup+6)) {
        maxusb.configuration_pending=true;
        maxusb.pending_configuration_id=maxusb.claimed_id;
        maxusb.pending_configuration_value=maxusb.claimed_setup[2];
    }
}
static void apply_pending_configuration(void)
{
    if (!maxusb.configuration_pending) return;
    uint8_t payload[16]={maxusb.pending_configuration_value,0,0,0,
                        1,2,64,0, 0x82,2,64,0, 0x83,2,64,0};
    if (payload[0]) payload[1]=3;
    fd_put16(payload+2,maxusb.pending_configuration_id);
    enum fd_status status=usb_core_configure(payload,payload[0] ? sizeof(payload) : 4);
    if (status==FD_OK) {
        maxusb.configuration_pending=false;
        maxusb.configured=payload[0];
        clear_endpoint(2); clear_endpoint(3);
        memset(&maxusb.out[1],0,sizeof(maxusb.out[1]));
        maxusb.regs[R_EPIRQ]&=(uint8_t)~IRQ_OUT1;
        maxusb.regs[R_EPSTALLS]&=0x63u;
        maxusb.regs[R_PINCTL]&=0x3fu;
    }
}
static void submit_packets(void)
{
    for (uint8_t ep=0;ep<4;++ep) {
        if (ep==1 || (ep && !maxusb.configured)) continue;
        tx_fifo_t *fifo=&maxusb.tx[ep];
        if (!fifo->count) continue;
        packet_t *p=&fifo->packets[fifo->head];
        if (p->submitted) continue;
        if (!ep && p->flags && !p->length && current_control() &&
            !control_has_in_data()) release_out(0);
        enum fd_status status=usb_core_write(ep,p->flags,p->id,p->data,p->length);
        if (status==FD_OK) p->submitted=true;
        else if (status!=FD_BUSY && status!=FD_STATE) {
            maxusb.fault=true;
            usb_core_disconnect();
        }
    }
}
static void try_acknowledge(void)
{
    if (!maxusb.ack_requested || !current_control()) return;
    /* IN data/status is completed by the core after the last packet. ACKSTAT
     * must not manufacture an additional IN packet during a control read. */
    if (control_has_in_data()) { maxusb.ack_requested=false; return; }
    if (maxusb.status_queued) { maxusb.ack_requested=false; return; }
    if (maxusb.tx[0].count) return;
    release_out(0);
    queue_packet(0,0,1,maxusb.claimed_id);
    maxusb.status_queued=true;
    note_configuration_status();
    maxusb.ack_requested=false;
}
void legacy_maxusb_poll(void)
{
    apply_pending_configuration();
    usb_event_t event;
    while (usb_core_get_event_held(&event)) {
        switch (event.type) {
        case USB_EV_RESET:
            clear_transfers();
            maxusb.regs[R_USBIRQ]|=USB_RESET|USB_RESET_DONE;
            break;
        case USB_EV_SETUP:
            /* Completion tickets survive an ordinary newer SETUP. Apply the
             * old, actually acknowledged configuration before replacing intent. */
            apply_pending_configuration();
            maxusb.configuration_pending=false;
            clear_control();
            memcpy(maxusb.setup,event.data,8);
            maxusb.setup_id=event.control_id;
            maxusb.setup_position=0; maxusb.setup_valid=true;
            maxusb.regs[R_EPIRQ]|=IRQ_SETUP;
            break;
        case USB_EV_OUT:
            if (event.ep>1 || maxusb.out[event.ep].valid) {
                maxusb.fault=true; usb_core_disconnect(); break;
            }
            if (!event.ep && event.control_id!=maxusb.setup_id) break;
            maxusb.out[event.ep].valid=true;
            maxusb.out[event.ep].id=event.control_id;
            maxusb.out[event.ep].length=(uint8_t)event.length;
            maxusb.out[event.ep].position=0;
            if (event.length) memcpy(maxusb.out[event.ep].data,event.data,event.length);
            maxusb.regs[R_EPIRQ]|=event.ep ? IRQ_OUT1 : IRQ_OUT0;
            break;
        case USB_EV_IN_COMPLETE:
            if (event.ep<4 && event.ep!=1) {
                tx_fifo_t *fifo=&maxusb.tx[event.ep];
                if (fifo->count) {
                    packet_t *p=&fifo->packets[fifo->head];
                    if (p->submitted && (!event.ep ? p->id==event.control_id : true)) {
                        fifo->head=(uint8_t)((fifo->head+1)%TX_DEPTH); --fifo->count;
                    }
                }
            }
            apply_pending_configuration();
            break;
        case USB_EV_IN_NAK:
            if (event.ep==2) maxusb.regs[R_PINCTL]|=0x40;
            if (event.ep==3) maxusb.regs[R_PINCTL]|=0x80;
            break;
        case USB_EV_SUSPEND: maxusb.regs[R_USBIRQ]|=USB_SUSPEND; break;
        case USB_EV_RESUME: maxusb.regs[R_USBIRQ]|=USB_ACTIVITY; break;
        case USB_EV_VBUS:
            if (event.data[0]) maxusb.regs[R_USBIRQ]|=USB_VBUS;
            else { clear_transfers(); maxusb.regs[R_USBIRQ]|=USB_NOVBUS; }
            break;
        case USB_EV_ERROR: maxusb.fault=true; clear_transfers(); break;
        default: break;
        }
    }
    try_acknowledge();
    submit_packets();
}

static enum fd_status preflight_write(uint8_t reg, uint8_t value)
{
    if (reg==R_EP0BC || reg==R_EP2BC || reg==R_EP3BC) {
        uint8_t ep=reg==R_EP0BC ? 0 : (uint8_t)(reg-5);
        if (value>64 || value>maxusb.tx[ep].used) return FD_INVALID;
        if (maxusb.tx[ep].count>=capacity(ep)) return FD_BUSY;
        if (!ep) {
            if (!current_control() || maxusb.status_queued) return FD_STATE;
            if (control_has_in_data()) {
                if (value>maxusb.in_remaining) return FD_INVALID;
            } else if (value) return FD_INVALID;
        }
        return FD_OK;
    }
    switch (reg) {
    case R_EPSTALLS:
        if (value&0x80) return FD_INVALID;
        if ((value&0x23) && !current_control()) return FD_STATE;
        if ((maxusb.regs[R_EPSTALLS]&0x23) && !(value&0x23)) return FD_UNSUPPORTED;
        return FD_OK;
    case R_CLRTOGS:
        /* Disabling endpoint hardware is outside this fixed device topology. */
        return (value&0xe3) ? FD_UNSUPPORTED : FD_OK;
    case R_EPIRQ: return (value&0xc0) ? FD_INVALID : FD_OK;
    case R_EPIEN: return (value&0xc0) ? FD_INVALID : FD_OK;
    case R_USBIRQ: case R_USBIEN: return FD_OK;
    case R_USBCTL:
        /* Physical oscillator power-down and remote wake are not emulated. */
        return (value&(0x07|CTL_POWERDOWN)) ? FD_UNSUPPORTED : FD_OK;
    case R_CPUCTL: return (value&0x3e) ? FD_INVALID : FD_OK;
    case R_PINCTL: return FD_OK;
    case R_FNADDR: return value>127 ? FD_INVALID : FD_OK;
    case R_MODE: return value ? FD_UNSUPPORTED : FD_OK;
    default: return FD_UNSUPPORTED;
    }
}
static enum fd_status set_stalls(uint8_t value)
{
    const uint8_t bits[3]={4,8,16}, addresses[3]={1,0x82,0x83};
    if (value&0x23) {
        enum fd_status s=usb_core_stall(0,maxusb.claimed_id);
        if (s!=FD_OK) return s;
        clear_endpoint(0); maxusb.ack_requested=false;
        maxusb.configuration_pending=false;
    }
    for (unsigned i=0;i<3;++i) {
        bool was=(maxusb.regs[R_EPSTALLS]&bits[i])!=0, now=(value&bits[i])!=0;
        if (was==now) continue;
        if (!maxusb.configured) return FD_STATE;
        enum fd_status s=now ? usb_core_stall(addresses[i],0) : usb_core_clear_halt(addresses[i]);
        if (s!=FD_OK) return s;
        if (now && i) clear_endpoint((uint8_t)(i+1));
    }
    maxusb.regs[R_EPSTALLS]=value&0x3fu;
    if (value&0x40) maxusb.ack_requested=true;
    return FD_OK;
}
static enum fd_status write_register(uint8_t reg, uint8_t value)
{
    if (reg==R_EP0BC || reg==R_EP2BC || reg==R_EP3BC) {
        uint8_t ep=reg==R_EP0BC ? 0 : (uint8_t)(reg-5), flags=0;
        if (!ep) {
            if (control_has_in_data()) {
                maxusb.in_remaining=(uint16_t)(maxusb.in_remaining-value);
                flags=(value<64 || !maxusb.in_remaining) ? 1 : 0;
            } else {
                flags=1;
                maxusb.status_queued=true;
                release_out(0);
                note_configuration_status();
            }
        }
        queue_packet(ep,value,flags,ep ? 0 : maxusb.claimed_id);
        maxusb.regs[reg]=value;
        return FD_OK;
    }
    switch (reg) {
    case R_EPSTALLS: return set_stalls(value);
    case R_CLRTOGS: {
        const uint8_t bits[3]={4,8,16}, addresses[3]={1,0x82,0x83};
        for (unsigned i=0;i<3;++i) if (value&bits[i]) {
            if (maxusb.configured) {
                enum fd_status s=usb_core_clear_halt(addresses[i]);
                if (s!=FD_OK) return s;
            }
            maxusb.regs[R_EPSTALLS]&=(uint8_t)~bits[i];
        }
        maxusb.regs[reg]=0; return FD_OK;
    }
    case R_EPIRQ:
        if (value&IRQ_OUT0) release_out(0);
        if (value&IRQ_OUT1) release_out(1);
        maxusb.regs[reg]&=(uint8_t)~(value&IRQ_SETUP); return FD_OK;
    case R_USBIRQ: maxusb.regs[reg]&=(uint8_t)~value; return FD_OK;
    case R_PINCTL:
        maxusb.regs[reg]=(uint8_t)((maxusb.regs[reg]&0xe0u&~value)|(value&0x1fu));
        /* Clearing a MAX INAK latch permits the next actual host NAK to
         * generate another event; it must not reset DATA0 or invent a token. */
        if (value&0x40) (void)usb_core_rearm_in_nak(2);
        if (value&0x80) (void)usb_core_rearm_in_nak(3);
        return FD_OK;
    case R_USBCTL: {
        uint8_t old=maxusb.regs[reg];
        if (value&CTL_RESET) {
            legacy_maxusb_reset(); maxusb.regs[R_USBIRQ]=0;
        } else if (old&CTL_RESET) {
            maxusb.regs[R_USBIRQ]|=board_clock_ok() ? USB_OSCOK : 0;
        }
        bool before=(old&CTL_CONNECT) && !(old&CTL_RESET);
        bool after=(value&CTL_CONNECT) && !(value&CTL_RESET);
        if (before && !after) { usb_core_disconnect(); clear_transfers(); }
        else if (!before && after) {
            enum fd_status s=usb_core_connect(64,1);
            if (s!=FD_OK) return s;
            clear_transfers(); maxusb.fault=false;
        }
        maxusb.regs[reg]=value; return FD_OK;
    }
    case R_FNADDR:
        if (usb_core_set_address(value,true)==FD_OK) return FD_OK;
        return usb_core_set_address(value,false);
    default: maxusb.regs[reg]=value; return FD_OK;
    }
}
static uint8_t read_register(uint8_t reg)
{
    if (reg==R_EPIRQ) return endpoint_irq();
    if (reg==R_EP0BC && maxusb.out[0].valid) return maxusb.out[0].length;
    if (reg==R_EP1BC) return maxusb.out[1].valid ? maxusb.out[1].length : 0;
    if (reg==R_FNADDR) { usb_snapshot_t s; usb_core_snapshot(&s); return s.address; }
    return maxusb.regs[reg];
}

enum fd_status legacy_maxusb_spi(const uint8_t *tx, uint8_t *rx, size_t length)
{
    if (!tx || !rx || !length || length>256) return FD_INVALID;
    legacy_maxusb_poll();
    uint8_t command=tx[0], reg=command>>3;
    bool write=(command&2)!=0, ack=(command&1)!=0;
    if (command&4) return FD_INVALID;
    if (maxusb.fault && !(write && reg==R_USBCTL)) return FD_STATE;
    size_t count=length-1;
    if (!count) {
        /* ACKSTAT is normally a command-only SPI transfer, not a FIFO read. */
        rx[0]=command_status();
        if (ack && current_control()) maxusb.ack_requested=true;
        try_acknowledge();
        submit_packets();
        return FD_OK;
    }
    /* Validate the whole SPI transaction before changing FIFO positions or any
     * USB-visible state. In particular BUSY must be safe to retry verbatim. */
    if (reg<=R_SUDFIFO) {
        if (write) {
            if (reg==R_EP1FIFO || reg==R_SUDFIFO) return FD_UNSUPPORTED;
            if (count>FIFO_SIZE-maxusb.tx[reg].used) return FD_INVALID;
            if (reg==0 && !current_control()) return FD_STATE;
        } else if (reg==R_SUDFIFO) {
            if (!maxusb.setup_valid || count>8u-maxusb.setup_position) return FD_STATE;
        } else if (reg<=R_EP1FIFO) {
            rx_fifo_t *out=&maxusb.out[reg];
            if (!out->valid || count>(size_t)(out->length-out->position)) return FD_STATE;
        } else return FD_UNSUPPORTED;
    } else {
        uint8_t r=reg;
        for (size_t i=1;i<length;++i,r=next_register(r)) {
            if (write) {
                enum fd_status s=preflight_write(r,tx[i]);
                if (s!=FD_OK) return s;
            } else if (r>R_FNADDR && r!=R_MODE) return FD_UNSUPPORTED;
        }
    }
    if (ack && current_control() && !control_has_in_data() && maxusb.tx[0].count)
        return FD_BUSY;
    rx[0]=command_status();
    if (reg<=R_SUDFIFO) {
        if (write) {
            tx_fifo_t *fifo=&maxusb.tx[reg];
            for (size_t i=1;i<length;++i) { uint8_t value=tx[i]; fifo->staging[fifo->used++]=value; rx[i]=0; }
        } else if (reg==R_SUDFIFO) {
            if (count && !maxusb.setup_position) {
                maxusb.claimed_id=maxusb.setup_id; maxusb.claimed_valid=true;
                memcpy(maxusb.claimed_setup,maxusb.setup,8);
                maxusb.in_remaining=fd_get16(maxusb.setup+6);
            }
            for (size_t i=1;i<length;++i) rx[i]=maxusb.setup[maxusb.setup_position++];
        } else {
            rx_fifo_t *out=&maxusb.out[reg];
            for (size_t i=1;i<length;++i) rx[i]=out->data[out->position++];
        }
    } else {
        for (size_t i=1;i<length;++i,reg=next_register(reg)) {
            if (write) {
                uint8_t value=tx[i]; rx[i]=0;
                enum fd_status s=write_register(reg,value);
                if (s!=FD_OK) { usb_core_disconnect(); maxusb.fault=true; return s; }
            } else rx[i]=read_register(reg);
        }
    }
    if (ack && current_control()) maxusb.ack_requested=true;
    try_acknowledge();
    submit_packets();
    return FD_OK;
}
