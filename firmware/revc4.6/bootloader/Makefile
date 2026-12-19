# CONTROL serial recovery loader for CH32V305RBT6 / FD21C RevC4.6.
WORKSPACE := $(abspath ../../..)
CROSS_COMPILE ?= $(WORKSPACE)/tools/riscv-c46/riscv-wch-gcc/bin/riscv32-wch-elf-
CC := $(CROSS_COMPILE)gcc
OBJCOPY := $(CROSS_COMPILE)objcopy
OBJDUMP := $(CROSS_COMPILE)objdump
SIZE := $(CROSS_COMPILE)size
NM := $(CROSS_COMPILE)nm
BUILD ?= ../build/control-boot
TARGET := $(BUILD)/fd21c-control-boot
VENDOR := ../vendor/wch
CPU := -march=rv32imac -mabi=ilp32
CPPFLAGS := -DCH32V30x_D8C -DHSE_VALUE=8000000 -DBOARD_UART_BAUD=115200u \
            -I. -I../include -I$(VENDOR)/Core -I$(VENDOR)/Peripheral/inc
COMMON_CFLAGS := $(CPU) -std=gnu11 -Os -g3 -ffunction-sections -fdata-sections \
                 -fno-common -fno-strict-aliasing -fstack-usage -MMD -MP \
                 -Wall -Wextra -Werror=attributes
CFLAGS := $(COMMON_CFLAGS) -Werror
LDFLAGS := $(CPU) -nostdlib -Tlinker.ld -Wl,--gc-sections,--cref \
           -Wl,-Map=$(TARGET).map -Wl,--print-memory-usage
LDLIBS := -Wl,--start-group -lc -lgcc -Wl,--end-group
LOCAL_SRC := core.c main.c platform_ch32.c
BOARD_SRC := board.c system_clock.c protocol.c
VENDOR_SRC := Core/core_riscv.c Peripheral/src/ch32v30x_rcc.c \
              Peripheral/src/ch32v30x_gpio.c Peripheral/src/ch32v30x_usart.c \
              Peripheral/src/ch32v30x_misc.c Peripheral/src/ch32v30x_flash.c
STARTUP := Startup/startup_ch32v30x_D8C.S
OBJECTS := $(addprefix $(BUILD)/boot/,$(LOCAL_SRC:.c=.o)) \
           $(addprefix $(BUILD)/src/,$(BOARD_SRC:.c=.o)) \
           $(addprefix $(BUILD)/vendor/,$(VENDOR_SRC:.c=.o)) \
           $(BUILD)/vendor/$(STARTUP:.S=.o)

.PHONY: all check size disassembly
all: $(TARGET).elf $(TARGET).bin $(TARGET).hex check size
$(TARGET).elf: $(OBJECTS) linker.ld
	$(CC) $(LDFLAGS) $(OBJECTS) $(LDLIBS) -o $@
$(BUILD)/boot/%.o: %.c Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(CFLAGS) -c $< -o $@
$(BUILD)/src/%.o: ../src/%.c Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(CFLAGS) -c $< -o $@
$(BUILD)/vendor/%.o: $(VENDOR)/%.c Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(COMMON_CFLAGS) -c $< -o $@
$(BUILD)/vendor/%.o: $(VENDOR)/%.S Makefile
	@mkdir -p $(@D)
	$(CC) $(CPU) $(CPPFLAGS) -g3 -MMD -MP -x assembler-with-cpp -c $< -o $@
$(TARGET).bin: $(TARGET).elf
	$(OBJCOPY) -O binary $< $@
$(TARGET).hex: $(TARGET).elf
	$(OBJCOPY) -O ihex $< $@
size: $(TARGET).elf
	$(SIZE) $< | tee $(TARGET).size.txt
check: $(TARGET).elf
	@$(NM) -u $< > $(BUILD)/undefined-symbols.txt
	@test ! -s $(BUILD)/undefined-symbols.txt
disassembly: $(TARGET).elf
	$(OBJDUMP) -d -S $< > $(TARGET).disasm.txt
-include $(OBJECTS:.o=.d)
