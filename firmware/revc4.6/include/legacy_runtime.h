#ifndef FD21C_LEGACY_RUNTIME_H
#define FD21C_LEGACY_RUNTIME_H

/* Main-loop service for the separately built GoodFET image. No interrupt
 * handler calls these routines. init resets the legacy session and USB state. */
void legacy_runtime_init(void);
void legacy_runtime_service(void);

#endif
