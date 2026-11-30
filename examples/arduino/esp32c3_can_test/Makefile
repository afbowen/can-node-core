EXAMPLE_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
ROOT := $(abspath $(EXAMPLE_DIR)/../../..)
ARDUINO_CLI ?= arduino-cli
PYTHON ?= python3
PORT ?= /dev/ttyACM0
CHANNEL ?= can0
BUILD_ROOT ?= $(ROOT)/build/esp32c3_can_test
BUILD_DIR := $(BUILD_ROOT)/arduino
METADATA_DIR := $(BUILD_ROOT)/metadata
FQBN := esp32:esp32:esp32c3:CDCOnBoot=cdc,FlashSize=4M,PartitionScheme=default
ESP32_CORE_VERSION := 3.3.12
ARDUINO_CLI_VERSION := 1.2.2
PACKAGE_URL := https://espressif.github.io/arduino-esp32/package_esp32_index.json

.PHONY: build check-tools metadata install-core upload-usb update-can test

build: check-tools metadata
	$(ARDUINO_CLI) compile --fqbn '$(FQBN)' --library '$(ROOT)' \
		--build-path '$(BUILD_DIR)' \
		--build-property 'compiler.cpp.extra_flags=-I$(METADATA_DIR)' '$(EXAMPLE_DIR)'

check-tools:
	@$(ARDUINO_CLI) version --format json | $(PYTHON) -c 'import json,sys; v=json.load(sys.stdin)["VersionString"]; sys.exit(0 if v == "$(ARDUINO_CLI_VERSION)" else "Expected Arduino CLI $(ARDUINO_CLI_VERSION), got " + v)'
	@$(ARDUINO_CLI) core list --format json | $(PYTHON) -c 'import json,sys; p=json.load(sys.stdin)["platforms"]; sys.exit(0 if any(x["id"] == "esp32:esp32" and x.get("installed_version") == "$(ESP32_CORE_VERSION)" for x in p) else "Install esp32:esp32@$(ESP32_CORE_VERSION) with make install-core")'

metadata:
	$(PYTHON) '$(ROOT)/tools/git_metadata.py' --repository '$(ROOT)' \
		--header '$(METADATA_DIR)/fw_build_metadata.h' \
		--manifest '$(METADATA_DIR)/build-manifest.json'

install-core:
	$(ARDUINO_CLI) core update-index --additional-urls '$(PACKAGE_URL)'
	$(ARDUINO_CLI) core install esp32:esp32@$(ESP32_CORE_VERSION) --additional-urls '$(PACKAGE_URL)'

# Explicit hardware actions: neither is part of the default build target.
upload-usb: build
	$(ARDUINO_CLI) upload --fqbn '$(FQBN)' --port '$(PORT)' --input-dir '$(BUILD_DIR)'

update-can: build
	$(PYTHON) '$(ROOT)/host/flash.py' '$(BUILD_DIR)/esp32c3_can_test.ino.bin' --channel '$(CHANNEL)' --node 1

test:
	cd '$(ROOT)' && $(PYTHON) -B -m unittest discover -s tests -v
