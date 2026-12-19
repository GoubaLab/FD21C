#ifndef FD21C_APP_H
#define FD21C_APP_H
#include "protocol.h"
void fd_dispatch(const fd_frame_t *request, fd_frame_t *response, uint32_t parser_errors);
#endif
