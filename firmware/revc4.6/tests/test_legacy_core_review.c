/* Verify real-core OUT ownership required by a register/FIFO compatibility
 * client, independently of the legacy register implementation. */
#include "usb_core.h"
#include "usb_hw.h"
#include "mock_hardware.h"
#include <stdio.h>
#include <string.h>

static unsigned checks;
#define LC(x) do { ++checks; if (!(x)) { \
    fprintf(stderr,"LEGACY CORE FAIL %s:%d: %s\n",__FILE__,__LINE__,#x); return 1; \
} } while (0)

int test_legacy_core_review(void)
{
    usb_event_t e;
    usb_snapshot_t s;
    const uint8_t cfg[]={1,1,1,2,64,0};
    const uint8_t packet[]={1,2,3};
    mock_reset(); usb_core_init(); usb_core_poll(true,true,true);
    LC(usb_core_connect(64,1)==FD_OK);
    LC(usb_core_configure(cfg,sizeof(cfg))==FD_OK);
    mock_out(1,packet,sizeof(packet));
    LC(!mock_hw.rx_armed[1]);
    LC(usb_core_get_event_held(&e) && e.type==USB_EV_OUT && e.ep==1);
    LC(e.length==3 && !memcmp(e.data,packet,3));
    LC(!mock_hw.rx_armed[1]);
    usb_core_snapshot(&s); LC(s.out_ready==2);
    LC(usb_core_release_out(8,0)==FD_INVALID);
    LC(usb_core_release_out(1,1)==FD_INVALID);
    LC(usb_core_release_out(1,0)==FD_OK);
    LC(mock_hw.rx_armed[1]);
    LC(usb_core_release_out(1,0)==FD_STATE);
    mock_out(1,packet,sizeof(packet));
    LC(usb_core_get_event_held(&e));
    LC(usb_core_stall(1,0)==FD_OK);
    LC(usb_core_release_out(1,0)==FD_OK);
    LC(!mock_hw.rx_armed[1]);
    LC(usb_core_clear_halt(1)==FD_OK && mock_hw.rx_armed[1]);

    uint8_t setup[]={0x40,1,0,0,0,0,128,0};
    mock_setup(setup);
    LC(usb_core_get_event_held(&e) && e.type==USB_EV_SETUP);
    uint16_t old=e.control_id;
    uint8_t full[64]={0};
    mock_out(0,full,64);
    LC(usb_core_get_event_held(&e) && e.type==USB_EV_OUT && e.control_id==old);
    LC(!mock_hw.rx_armed[0]);
    LC(usb_core_release_out(0,old)==FD_OK && mock_hw.rx_armed[0]);
    mock_out(0,packet,3);
    LC(usb_core_get_event_held(&e) && e.type==USB_EV_OUT);
    LC(usb_core_write(0,1,old,NULL,0)==FD_STATE); /* OUT not consumed yet. */
    LC(usb_core_release_out(0,old)==FD_OK && !mock_hw.rx_armed[0]);
    LC(usb_core_write(0,1,old,NULL,0)==FD_OK);
    mock_in_complete(0);
    LC(usb_core_get_event_held(&e) && e.type==USB_EV_IN_COMPLETE);

    mock_setup(setup);
    LC(usb_core_get_event_held(&e) && e.type==USB_EV_SETUP);
    old=e.control_id;
    mock_out(0,full,64);
    LC(usb_core_get_event_held(&e) && e.type==USB_EV_OUT);
    mock_setup(setup);
    LC(usb_core_get_event_held(&e) && e.type==USB_EV_SETUP && e.control_id!=old);
    uint16_t fresh=e.control_id;
    mock_out(0,full,64);
    LC(usb_core_get_event_held(&e) && e.type==USB_EV_OUT);
    LC(usb_core_release_out(0,old)==FD_STATE && !mock_hw.rx_armed[0]);
    LC(usb_core_release_out(0,fresh)==FD_OK && mock_hw.rx_armed[0]);
    usb_core_disconnect();
    LC(usb_core_release_out(0,fresh)==FD_STATE);
    printf("legacy OUT ownership review: %u checks passed\n",checks);
    return 0;
}
