# FD21C RevC4.6 / CH32V305RBT6. GNU make, pinned WCH GCC with fast ISR support.
# Run: make -C firmware/revc4.6
# Override on another machine: make CROSS_COMPILE=/path/to/riscv32-wch-elf-
WORKSPACE := $(abspath ../..)
.DEFAULT_GOAL := all
CROSS_COMPILE ?= $(WORKSPACE)/tools/riscv-c46/riscv-wch-gcc/bin/riscv32-wch-elf-
CC := $(CROSS_COMPILE)gcc
OBJCOPY := $(CROSS_COMPILE)objcopy
OBJDUMP := $(CROSS_COMPILE)objdump
SIZE := $(CROSS_COMPILE)size
NM := $(CROSS_COMPILE)nm
MODE ?= unified
LAYOUT ?= direct
ifeq ($(LAYOUT),iap)
ifneq ($(MODE),unified)
$(error LAYOUT=iap requires MODE=unified)
endif
BUILD ?= build/iap-app
LINKER := linker-iap.ld
FLASH_LIMIT := 110592
else ifeq ($(LAYOUT),direct)
LINKER := linker.ld
FLASH_LIMIT := 131072
else
$(error LAYOUT must be direct or iap)
endif
ifeq ($(MODE),goodfet)
BUILD ?= build/goodfet
TARGET := $(BUILD)/fd21c-revc4.6-goodfet
else ifeq ($(MODE),unified)
BUILD ?= build/fw
TARGET := $(BUILD)/fd21c-revc4.6
else ifeq ($(MODE),native)
BUILD ?= build/native-fw
TARGET := $(BUILD)/fd21c-revc4.6
else
$(error MODE must be unified, native or goodfet)
endif
VENDOR := vendor/wch
CPU := -march=rv32imac -mabi=ilp32
CPPFLAGS := -DCH32V30x_D8C -DHSE_VALUE=8000000 -Iinclude \
            -I$(VENDOR)/Core -I$(VENDOR)/Peripheral/inc
ifeq ($(LAYOUT),iap)
CPPFLAGS += -DFD_IAP_APPLICATION=1
endif
ifeq ($(MODE),goodfet)
CPPFLAGS += -DFD_LEGACY_GOODFET=1 -DBOARD_UART_BAUD=115200u
endif
ifeq ($(MODE),unified)
CPPFLAGS += -DFD_UNIFIED_RUNTIME=1 -DBOARD_UART_BAUD=115200u
endif
COMMON_CFLAGS := $(CPU) -std=gnu11 -Os -g3 -ffunction-sections -fdata-sections \
                 -fno-common -fno-strict-aliasing -fstack-usage -MMD -MP \
                 -Wall -Wextra -Werror=attributes
CFLAGS := $(COMMON_CFLAGS) -Werror
VENDOR_CFLAGS := $(COMMON_CFLAGS)
LDFLAGS := $(CPU) -nostdlib -T$(LINKER) -Wl,--gc-sections,--cref \
           -Wl,-Map=$(TARGET).map -Wl,--print-memory-usage
LDLIBS := -Wl,--start-group -lc -lgcc -Wl,--end-group

APP_SRC := src/main.c src/app.c src/protocol.c src/usb_core.c \
           src/usb_hw_ch32.c src/board.c src/system_clock.c
ifeq ($(MODE),unified)
APP_SRC += src/unified_runtime.c src/legacy_transport.c src/legacy_maxusb.c
endif
ifeq ($(MODE),goodfet)
APP_SRC := src/main_legacy.c src/legacy_runtime.c src/legacy_transport.c src/legacy_maxusb.c \
           src/usb_core.c src/usb_hw_ch32.c src/board.c src/system_clock.c
endif
VENDOR_SRC := $(VENDOR)/Core/core_riscv.c \
              $(VENDOR)/Peripheral/src/ch32v30x_rcc.c \
              $(VENDOR)/Peripheral/src/ch32v30x_gpio.c \
              $(VENDOR)/Peripheral/src/ch32v30x_usart.c \
              $(VENDOR)/Peripheral/src/ch32v30x_misc.c
STARTUP := $(VENDOR)/Startup/startup_ch32v30x_D8C.S
OBJECTS := $(addprefix $(BUILD)/,$(APP_SRC:.c=.o) $(VENDOR_SRC:.c=.o) $(STARTUP:.S=.o))
DEPS := $(OBJECTS:.o=.d)
MODE_STAMP := $(BUILD)/.mode-$(MODE)-$(LAYOUT)
# macOS ships make 3.81: rapid rebuilds may share a one-second timestamp.
# Force both compilation and linking on mode changes, not only stamp mtimes.
ifeq ($(wildcard $(MODE_STAMP)),)
.PHONY: mode_changed
$(OBJECTS) $(TARGET).elf $(TARGET).bin $(TARGET).hex: mode_changed
endif

.PHONY: all goodfet clean size check disassembly test-hal
all: $(TARGET).elf $(TARGET).bin $(TARGET).hex check size

goodfet:
	$(MAKE) MODE=goodfet BUILD=build/goodfet all disassembly

$(TARGET).elf: $(OBJECTS) $(LINKER)
	@mkdir -p $(@D)
	$(CC) $(LDFLAGS) $(OBJECTS) $(LDLIBS) -o $@

$(MODE_STAMP):
	@mkdir -p $(@D)
	@rm -f $(BUILD)/.mode-*
	@touch $@

$(BUILD)/src/%.o: src/%.c Makefile $(MODE_STAMP)
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(CFLAGS) -c $< -o $@

$(BUILD)/vendor/%.o: vendor/%.c Makefile $(MODE_STAMP)
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(VENDOR_CFLAGS) -c $< -o $@

$(BUILD)/vendor/%.o: vendor/%.S Makefile $(MODE_STAMP)
	@mkdir -p $(@D)
	$(CC) $(CPU) $(CPPFLAGS) -g3 -MMD -MP -x assembler-with-cpp -c $< -o $@

$(TARGET).bin: $(TARGET).elf
	$(OBJCOPY) -O binary $< $@

$(TARGET).hex: $(TARGET).elf
	$(OBJCOPY) -O ihex $< $@

size: $(TARGET).elf
	$(SIZE) $< | tee $(TARGET).size.txt

check: $(TARGET).elf
	@$(SIZE) $< | awk 'NR == 2 { flash=$$1+$$2; ram=$$2+$$3; \
	  printf "Budget: Flash %d / $(FLASH_LIMIT) bytes; RAM incl. 4096-byte stack %d / 32768 bytes\n", flash,ram; \
	  if (flash > $(FLASH_LIMIT) || ram > 32768) exit 1; }'
	@$(NM) -u $< > $(BUILD)/undefined-symbols.txt
	@test ! -s $(BUILD)/undefined-symbols.txt || \
	  { cat $(BUILD)/undefined-symbols.txt; exit 1; }

test-hal:
	python3 tests/hal/run.py

# Inspect real IRQ prologues/epilogues and register writes when reviewing.
disassembly: $(TARGET).elf
	$(OBJDUMP) -d -S $< > $(TARGET).disasm.txt

# Removes only products under the explicitly selected firmware BUILD directory.
clean:
	rm -f $(OBJECTS) $(DEPS) $(OBJECTS:.o=.su) $(TARGET).elf $(TARGET).bin \
	      $(TARGET).hex $(TARGET).map $(TARGET).size.txt $(TARGET).disasm.txt \
	      $(BUILD)/undefined-symbols.txt

-include $(DEPS)
