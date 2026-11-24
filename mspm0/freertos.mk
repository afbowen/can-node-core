# Application-only GCC/FreeRTOS build; the installed CSC remains unchanged.
.DEFAULT_GOAL := all
UPDATER_DIR ?= $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/..)
SDK_DIR ?= $(abspath $(UPDATER_DIR)/../mspm0-sdk)
BOARD_DIR ?= $(CURDIR)/board
APP_SOURCES ?= $(CURDIR)/app_main.c
BUILD_DIR ?= $(CURDIR)/build
BUILD_ID ?= 1
FW_REPOSITORY ?= $(CURDIR)
FW_REVISION ?=
FW_DIRTY ?=
SYSCONFIG ?= $(HOME)/ti/sysconfig_1.28.2/sysconfig_cli.sh
CROSS_COMPILE ?= arm-none-eabi-
HOST_CC ?= gcc
MSPM0_DIR := $(UPDATER_DIR)/mspm0
KERNEL_DIR := $(SDK_DIR)/kernel/freertos/Source
SDK_COMMIT := e6793f41ce464fe78f03f100e715d5e30b43f25a
CORE := protocol journal boot_policy image backend
SERVICE := service application_driver freertos
KERNEL := croutine event_groups list queue stream_buffer tasks timers \
          portable/MemMang/heap_4 portable/GCC/ARM_CM0/port portable/GCC/ARM_CM0/portasm
STARTUP := $(SDK_DIR)/source/ti/devices/msp/m0p/startup_system_files/gcc/startup_mspm0g351x_gcc.c
DRIVERLIB := $(SDK_DIR)/source/ti/driverlib/lib/gcc/m0p/mspm0gx51x/driverlib.a
CPUFLAGS := -mcpu=cortex-m0plus -march=armv6s-m -mthumb -mfloat-abi=soft
CFLAGS := $(CPUFLAGS) -std=c99 -O2 -g -Wall -Wextra -Werror \
          -ffunction-sections -fdata-sections -MMD -MP
CPPFLAGS := -I$(CURDIR) -I$(MSPM0_DIR) -I$(UPDATER_DIR)/common -I$(BUILD_DIR) -I$(BUILD_DIR)/board \
            -I$(SDK_DIR) -I$(SDK_DIR)/source -I$(SDK_DIR)/source/third_party/CMSIS/Core/Include \
            -I$(KERNEL_DIR)/include -I$(KERNEL_DIR)/portable/GCC/ARM_CM0 \
            @$(BUILD_DIR)/board/device.opt -include $(CURDIR)/app_config.h \
            -DFW_NODE=FW_NODE_ID -DFW_BUILD_ID=$(BUILD_ID)
OBJECTS := $(addprefix $(BUILD_DIR)/,$(addsuffix .o,$(CORE) $(SERVICE))) \
           $(BUILD_DIR)/startup.o $(BUILD_DIR)/board.o $(BUILD_DIR)/board_init.o \
           $(BUILD_DIR)/heartbeat.o
APP_OBJECTS := $(addprefix $(BUILD_DIR)/app/,$(notdir $(APP_SOURCES:.c=.o)))
KERNEL_OBJECTS := $(addprefix $(BUILD_DIR)/kernel/,$(addsuffix .o,$(KERNEL)))
LDFLAGS := $(CPUFLAGS) -nostartfiles --specs=nano.specs --specs=nosys.specs \
           -Wl,--gc-sections,--nmagic,--undefined=fw_node_type \
           -Wl,--defsym=FLASH_ORIGIN=0x4000,--defsym=FLASH_LENGTH=0x3c000 \
           -T$(MSPM0_DIR)/linker.lds
TEST_DIR := $(UPDATER_DIR)/tests/mspm0_freertos
HOST_FLAGS := -std=c99 -Wall -Wextra -Werror -I$(CURDIR) -I$(MSPM0_DIR) -I$(UPDATER_DIR)/common -I$(BUILD_DIR) \
              -include $(CURDIR)/app_config.h -DFW_NODE=FW_NODE_ID -DFW_BUILD_ID=$(BUILD_ID)

.PHONY: all check-sdk test clean FORCE
all: $(BUILD_DIR)/app.bin

FORCE:

# Check every invocation; unchanged content keeps its mtime and object identity.
$(BUILD_DIR)/fw_build_metadata.h: FORCE $(UPDATER_DIR)/tools/git_metadata.py
	python3 $(UPDATER_DIR)/tools/git_metadata.py --repository "$(FW_REPOSITORY)" \
	    --header $@ --manifest $(BUILD_DIR)/build-manifest.json \
	    --revision "$(FW_REVISION)" --dirty "$(FW_DIRTY)"

$(BUILD_DIR)/service.o: $(BUILD_DIR)/fw_build_metadata.h

$(BUILD_DIR)/heartbeat.o: $(UPDATER_DIR)/common/heartbeat.c $(UPDATER_DIR)/common/heartbeat.h $(BUILD_DIR)/board.stamp
	$(CROSS_COMPILE)gcc $(CPPFLAGS) $(CFLAGS) -c $< -o $@

# Build the pinned kernel sources, never a stale/precompiled FreeRTOS library.
check-sdk:
	@test "$$(git -C $(SDK_DIR) rev-parse HEAD)" = "$(SDK_COMMIT)" || { echo 'Wrong MSPM0 SDK revision' >&2; exit 1; }
	@git -C $(SDK_DIR) diff --quiet HEAD -- kernel/freertos source/ti/devices/msp/m0p/startup_system_files/gcc source/ti/driverlib || { echo 'SDK runtime sources have local changes' >&2; exit 1; }

$(BUILD_DIR)/protocol_constants.h: $(UPDATER_DIR)/protocol.json $(MSPM0_DIR)/generate_protocol.py
	mkdir -p $(@D)
	python3 $(MSPM0_DIR)/generate_protocol.py $< $@

$(BUILD_DIR)/board.stamp: $(BOARD_DIR)/board.syscfg $(MAKEFILE_LIST) | check-sdk
	mkdir -p $(BUILD_DIR)/board
	$(SYSCONFIG) --compiler gcc --product $(SDK_DIR)/.metadata/product.json --output $(BUILD_DIR)/board $<
	touch $@

$(BUILD_DIR)/%.o: $(MSPM0_DIR)/%.c $(BUILD_DIR)/protocol_constants.h $(BUILD_DIR)/board.stamp
	$(CROSS_COMPILE)gcc $(CPPFLAGS) $(CFLAGS) -c $< -o $@

vpath %.c $(sort $(dir $(APP_SOURCES)))
$(BUILD_DIR)/app/%.o: %.c $(BUILD_DIR)/protocol_constants.h $(BUILD_DIR)/board.stamp
	mkdir -p $(@D)
	$(CROSS_COMPILE)gcc $(CPPFLAGS) $(CFLAGS) -c $< -o $@

$(BUILD_DIR)/kernel/%.o: $(KERNEL_DIR)/%.c $(BUILD_DIR)/board.stamp
	mkdir -p $(@D)
	$(CROSS_COMPILE)gcc $(CPPFLAGS) $(CFLAGS) -c $< -o $@

$(BUILD_DIR)/libfreertos.a: $(KERNEL_OBJECTS)
	$(CROSS_COMPILE)ar rcs $@ $^

$(BUILD_DIR)/startup.o: $(STARTUP) $(BUILD_DIR)/board.stamp
	$(CROSS_COMPILE)gcc $(CPPFLAGS) $(CFLAGS) -c $< -o $@

$(BUILD_DIR)/board.o: $(BUILD_DIR)/board.stamp
	$(CROSS_COMPILE)gcc $(CPPFLAGS) $(CFLAGS) -c $(BUILD_DIR)/board/ti_msp_dl_config.c -o $@

$(BUILD_DIR)/board_init.o: $(BOARD_DIR)/board.c $(BUILD_DIR)/board.stamp
	$(CROSS_COMPILE)gcc $(CPPFLAGS) $(CFLAGS) -c $< -o $@

$(BUILD_DIR)/app.elf: $(OBJECTS) $(APP_OBJECTS) $(BUILD_DIR)/libfreertos.a $(MSPM0_DIR)/linker.lds $(MAKEFILE_LIST) $(DRIVERLIB)
	$(CROSS_COMPILE)gcc $(LDFLAGS) $(OBJECTS) $(APP_OBJECTS) $(BUILD_DIR)/libfreertos.a $(DRIVERLIB) \
	    -Wl,-Map,$(@:.elf=.map) -lc -lgcc -o $@
	$(CROSS_COMPILE)size $@

$(BUILD_DIR)/app.bin: $(BUILD_DIR)/app.elf
	$(CROSS_COMPILE)objcopy -O binary $< $@

$(BUILD_DIR)/libservice_test.so: $(addprefix $(MSPM0_DIR)/,$(addsuffix .c,$(CORE) service)) \
    $(UPDATER_DIR)/tests/mspm0/flash_model.c $(TEST_DIR)/service_model.c \
    $(UPDATER_DIR)/common/heartbeat.c $(UPDATER_DIR)/common/heartbeat.h \
    $(BUILD_DIR)/protocol_constants.h $(BUILD_DIR)/fw_build_metadata.h $(MSPM0_DIR)/service.h $(CURDIR)/app_config.h
	$(HOST_CC) $(HOST_FLAGS) -fPIC -shared $(filter %.c,$^) -Wl,--wrap=hw_watchdog_feed -o $@

test: all $(BUILD_DIR)/libservice_test.so
	PYTHONDONTWRITEBYTECODE=1 MSPM0_FREERTOS_BUILD_DIR=$(BUILD_DIR) CROSS_COMPILE=$(CROSS_COMPILE) FW_BUILD_ID=$(BUILD_ID) python3 -m unittest discover -s $(TEST_DIR) -v

clean:
	rm -rf $(BUILD_DIR)

-include $(OBJECTS:.o=.d) $(APP_OBJECTS:.o=.d) $(KERNEL_OBJECTS:.o=.d)
