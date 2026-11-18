# MSPM0G3519, GCC, NoRTOS. The consuming project owns board/ and its application.
.DEFAULT_GOAL := all
UPDATER_DIR ?= $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/..)
SDK_DIR ?= $(abspath $(UPDATER_DIR)/../mspm0-sdk)
BOARD_DIR ?= $(CURDIR)/board
APP_SOURCES ?= $(CURDIR)/app_main.c
BUILD_DIR ?= $(CURDIR)/build
SYSCONFIG ?= $(HOME)/ti/sysconfig_1.28.2/sysconfig_cli.sh
CROSS_COMPILE ?= arm-none-eabi-
HOST_CC ?= gcc
NODE ?= 1
MSPM0_DIR := $(UPDATER_DIR)/mspm0
MSPM0_TESTS := $(UPDATER_DIR)/tests/mspm0
CORE := protocol journal boot_policy image backend
CFLAGS := -std=c99 -Wall -Wextra -Werror -Os -g -I$(MSPM0_DIR) -I$(BUILD_DIR) -I$(BOARD_DIR)
ARMFLAGS := $(CFLAGS) -mcpu=cortex-m0plus -mthumb -mfloat-abi=soft -ffunction-sections -fdata-sections -MMD -MP -DFW_NODE=$(NODE)
CPPFLAGS := -I$(BUILD_DIR)/board -I$(SDK_DIR)/source -I$(SDK_DIR)/source/third_party/CMSIS/Core/Include @$(BUILD_DIR)/board/device.opt
STARTUP := $(SDK_DIR)/source/ti/devices/msp/m0p/startup_system_files/gcc/startup_mspm0g351x_gcc.c
DRIVERLIB := $(SDK_DIR)/source/ti/driverlib/lib/gcc/m0p/mspm0gx51x/driverlib.a
OBJECTS := $(addprefix $(BUILD_DIR)/,$(addsuffix .o,$(CORE))) $(BUILD_DIR)/mspm0.o $(BUILD_DIR)/startup.o $(BUILD_DIR)/board.o $(BUILD_DIR)/jump.o
APP_OBJECTS := $(addprefix $(BUILD_DIR)/app/,$(notdir $(APP_SOURCES:.c=.o)))
LDFLAGS := -mcpu=cortex-m0plus -mthumb -nostartfiles --specs=nano.specs --specs=nosys.specs -Wl,--gc-sections,--nmagic
TEST_ENV := PYTHONDONTWRITEBYTECODE=1 MSPM0_BUILD_DIR=$(BUILD_DIR)

.PHONY: all clean flash test-protocol commission-helper
all: $(BUILD_DIR)/boot.bin $(BUILD_DIR)/app.bin

# Host commissioning diagnostic only: never linked into CSC or application.
commission-helper: $(BUILD_DIR)/blank_check.bin
$(BUILD_DIR)/blank_check.elf: $(UPDATER_DIR)/tools/mspm0/blank_check.c $(UPDATER_DIR)/tools/mspm0/blank_check.lds $(DRIVERLIB)
	mkdir -p $(BUILD_DIR)
	$(CROSS_COMPILE)gcc $(ARMFLAGS) -D__MSPM0G3519__ -I$(SDK_DIR)/source -I$(SDK_DIR)/source/third_party/CMSIS/Core/Include -nostdlib -Wl,--gc-sections,--nmagic -T$(UPDATER_DIR)/tools/mspm0/blank_check.lds $< $(DRIVERLIB) -lgcc -o $@

$(BUILD_DIR)/protocol_constants.h: $(UPDATER_DIR)/protocol.json $(MSPM0_DIR)/generate_protocol.py
	mkdir -p $(BUILD_DIR)
	python3 $(MSPM0_DIR)/generate_protocol.py $< $@

$(BUILD_DIR)/board.stamp: $(BOARD_DIR)/board.syscfg $(MAKEFILE_LIST)
	mkdir -p $(BUILD_DIR)/board
	$(SYSCONFIG) --compiler gcc --product $(SDK_DIR)/.metadata/product.json --output $(BUILD_DIR)/board $<
	touch $@

$(BUILD_DIR)/%.o: $(MSPM0_DIR)/%.c $(BUILD_DIR)/protocol_constants.h $(BUILD_DIR)/board.stamp
	$(CROSS_COMPILE)gcc $(CPPFLAGS) $(ARMFLAGS) -c $< -o $@

$(BUILD_DIR)/mspm0.o: $(BOARD_DIR)/mspm0.c $(BUILD_DIR)/protocol_constants.h $(BUILD_DIR)/board.stamp
	$(CROSS_COMPILE)gcc $(CPPFLAGS) $(ARMFLAGS) -c $< -o $@

# Application objects have their own directory and never enter the CSC link.
vpath %.c $(sort $(dir $(APP_SOURCES)))
$(BUILD_DIR)/app/%.o: %.c $(BUILD_DIR)/protocol_constants.h $(BUILD_DIR)/board.stamp
	mkdir -p $(@D)
	$(CROSS_COMPILE)gcc $(CPPFLAGS) $(ARMFLAGS) -c $< -o $@

$(BUILD_DIR)/startup.o: $(STARTUP) $(BUILD_DIR)/board.stamp
	$(CROSS_COMPILE)gcc $(CPPFLAGS) $(ARMFLAGS) -c $< -o $@

$(BUILD_DIR)/board.o: $(BUILD_DIR)/board.stamp
	$(CROSS_COMPILE)gcc $(CPPFLAGS) $(ARMFLAGS) -c $(BUILD_DIR)/board/ti_msp_dl_config.c -o $@

$(BUILD_DIR)/jump.o: $(MSPM0_DIR)/jump.S
	mkdir -p $(BUILD_DIR)
	$(CROSS_COMPILE)gcc -mcpu=cortex-m0plus -mthumb -c $< -o $@

$(BUILD_DIR)/boot.elf: $(OBJECTS) $(BUILD_DIR)/boot_main.o $(MSPM0_DIR)/linker.lds $(MAKEFILE_LIST)
	$(CROSS_COMPILE)gcc $(LDFLAGS) -Wl,--defsym=FLASH_ORIGIN=0,--defsym=FLASH_LENGTH=0x4000 -T$(MSPM0_DIR)/linker.lds $(filter %.o,$^) $(DRIVERLIB) -Wl,-Map,$(@:.elf=.map) -lc -lgcc -o $@
	$(CROSS_COMPILE)size $@

$(BUILD_DIR)/app.elf: $(OBJECTS) $(APP_OBJECTS) $(MSPM0_DIR)/linker.lds $(MAKEFILE_LIST)
	$(CROSS_COMPILE)gcc $(LDFLAGS) -Wl,--defsym=FLASH_ORIGIN=0x4000,--defsym=FLASH_LENGTH=0x3c000 -T$(MSPM0_DIR)/linker.lds $(filter %.o,$^) $(DRIVERLIB) -Wl,-Map,$(@:.elf=.map) -lc -lgcc -o $@
	$(CROSS_COMPILE)size $@

$(BUILD_DIR)/%.bin: $(BUILD_DIR)/%.elf
	$(CROSS_COMPILE)objcopy -O binary $< $@

$(BUILD_DIR)/nonmain-baseline/stamp: $(BOARD_DIR)/nonmain_baseline.syscfg $(MAKEFILE_LIST)
	mkdir -p $(BUILD_DIR)/nonmain-baseline
	$(SYSCONFIG) --compiler gcc --product $(SDK_DIR)/.metadata/product.json --output $(BUILD_DIR)/nonmain-baseline $<
	touch $@

# Schema only: never linked into CSC or application and never flashed directly.
$(BUILD_DIR)/nonmain-baseline/bcr.bin: $(BUILD_DIR)/nonmain-baseline/stamp $(BUILD_DIR)/board.stamp
	$(CROSS_COMPILE)gcc -I$(BUILD_DIR)/nonmain-baseline $(CPPFLAGS) $(ARMFLAGS) -fshort-enums -c $(BUILD_DIR)/nonmain-baseline/boot_config.c -o $(BUILD_DIR)/nonmain-baseline/config.o
	$(CROSS_COMPILE)objcopy -O binary --only-section=.BCRConfig $(BUILD_DIR)/nonmain-baseline/config.o $@

$(BUILD_DIR)/libprotocol_test.so: $(MSPM0_DIR)/protocol.c $(MSPM0_DIR)/protocol.h $(MSPM0_TESTS)/fake_platform.c $(BUILD_DIR)/protocol_constants.h
	$(HOST_CC) $(CFLAGS) -fPIC -shared $(MSPM0_DIR)/protocol.c $(MSPM0_TESTS)/fake_platform.c -o $@

$(BUILD_DIR)/libstorage_test.so: $(addprefix $(MSPM0_DIR)/,$(addsuffix .c,$(CORE))) $(MSPM0_TESTS)/flash_model.c $(MSPM0_DIR)/boot_state.h $(MSPM0_DIR)/layout.h $(MSPM0_DIR)/hardware.h $(MSPM0_DIR)/backend.h $(BUILD_DIR)/protocol_constants.h
	$(HOST_CC) $(CFLAGS) -fPIC -shared $(filter %.c,$^) -o $@

test-protocol: $(BUILD_DIR)/libprotocol_test.so
	$(TEST_ENV) python3 -m unittest discover -s $(MSPM0_TESTS) -p test_protocol.py -v


flash:
	@echo 'Use tools/commission.py with a reviewed fresh-board plan; no implicit flash target.' >&2
	@exit 1

clean:
	rm -rf $(BUILD_DIR)

-include $(wildcard $(BUILD_DIR)/*.d $(BUILD_DIR)/app/*.d)
