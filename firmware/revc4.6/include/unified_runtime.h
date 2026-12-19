#ifndef FD21C_UNIFIED_RUNTIME_H
#define FD21C_UNIFIED_RUNTIME_H

enum fd_runtime_mode { FD_MODE_AUTO, FD_MODE_LEGACY, FD_MODE_NATIVE, FD_MODE_CONFIRM };
/* Main-loop only. init detaches USB and schedules a return to 115200 after
 * queued TX drains. service never consumes USB events for the inactive mode. */
void unified_runtime_init(void);
void unified_runtime_service(void);
enum fd_runtime_mode unified_runtime_mode(void);

#endif
