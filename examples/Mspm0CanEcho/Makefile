UPDATER_DIR := $(abspath ../..)
BOARD_DIR := $(CURDIR)/board
APP_SOURCES := $(CURDIR)/app_main.c
include $(UPDATER_DIR)/mspm0/mspm0.mk

# Second echo build is only a regression/update fixture.
all: $(BUILD_DIR)/app2.bin
$(BUILD_DIR)/app2_main.o: app_main.c $(BUILD_DIR)/protocol_constants.h $(BUILD_DIR)/board.stamp
	$(CROSS_COMPILE)gcc $(CPPFLAGS) $(ARMFLAGS) -DFW_BUILD_ID=2 -c $< -o $@

$(BUILD_DIR)/app2.elf: $(OBJECTS) $(BUILD_DIR)/app2_main.o $(MSPM0_DIR)/linker.lds $(MAKEFILE_LIST)
	$(CROSS_COMPILE)gcc $(LDFLAGS) -Wl,--defsym=FLASH_ORIGIN=0x4000,--defsym=FLASH_LENGTH=0x3c000 -T$(MSPM0_DIR)/linker.lds $(filter %.o,$^) $(DRIVERLIB) -Wl,-Map,$(@:.elf=.map) -lc -lgcc -o $@
	$(CROSS_COMPILE)size $@

.PHONY: test
# Full regression fixtures use the unmodified echo example (including app2).
test: all $(BUILD_DIR)/app2.bin $(BUILD_DIR)/libprotocol_test.so $(BUILD_DIR)/libstorage_test.so $(BUILD_DIR)/nonmain-baseline/bcr.bin
	$(TEST_ENV) python3 -m unittest discover -s $(MSPM0_TESTS) -v

