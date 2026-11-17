#include "protocol.h"
#include <string.h>

static uint32_t read32(const uint8_t *data)
{
    return (uint32_t)data[0] | (uint32_t)data[1] << 8 |
        (uint32_t)data[2] << 16 | (uint32_t)data[3] << 24;
}

static void write32(uint8_t *data, uint32_t value)
{
    for (unsigned i = 0; i < 4; ++i) {
        data[i] = (uint8_t)(value >> (8 * i));
    }
}

uint32_t fw_crc32_update(uint32_t crc, const uint8_t *data, size_t length)
{
    for (size_t i = 0; i < length; ++i) {
        crc ^= data[i];
        for (unsigned bit = 0; bit < 8; ++bit) {
            crc = (crc >> 1) ^ ((crc & 1) ? 0xedb88320U : 0);
        }
    }
    return crc;
}

static void reply(const struct fw_update *update, uint8_t command,
    uint8_t result, uint32_t value)
{
    uint8_t data[6] = {command, result};
    write32(data + 2, value);
    fw_platform_send(FW_STATUS_ID_BASE + update->node, data, sizeof(data));
}

static void abort_transfer(struct fw_update *update)
{
    fw_platform_abort();
    update->state = FW_READY;
    update->expected = 0;
    update->committed = 0;
    update->receiving_block = false;
    update->block_length = 0;
    update->block_used = 0;
    update->next_sequence = 0;
    update->crc = UINT32_MAX;
}

bool fw_init(struct fw_update *update, uint8_t node, uint32_t boot_id,
    bool pending, uint32_t boot_started_ms)
{
    if (node == 0 || node > 31) {
        return false;
    }
    memset(update, 0, sizeof(*update));
    update->node = node;
    update->boot_id = boot_id;
    update->boot_started_ms = boot_started_ms;
    update->state = pending ? FW_PENDING : FW_READY;
    update->crc = UINT32_MAX;
    return true;
}

static void check_deadline(struct fw_update *update, uint32_t now_ms)
{
    if (update->state == FW_PENDING &&
        now_ms - update->boot_started_ms >= FW_CONFIRMATION_TIMEOUT_MS) {
        update->state = FW_ROLLBACK;
        fw_platform_reboot(true);
    }
}

void fw_poll(struct fw_update *update, uint32_t now_ms)
{
    check_deadline(update, now_ms);
    if (update->state == FW_ROLLBACK) {
        fw_platform_reboot(true);
        return;
    }
    if (update->state == FW_REBOOTING &&
        (int32_t)(now_ms - update->reboot_at_ms) >= 0) {
        fw_platform_reboot(false);
        return;
    }
    fw_platform_watchdog_feed();
    if (update->state == FW_RECEIVING &&
        now_ms - update->last_activity_ms >= 10000) {
        abort_transfer(update);
    }
}

static void ping(const struct fw_update *update, uint32_t now_ms)
{
    uint32_t seconds = (now_ms - update->boot_started_ms) / 1000;
    uint16_t uptime = seconds > UINT16_MAX ? UINT16_MAX : (uint16_t)seconds;
    uint8_t data[8] = {FW_CMD_PING, update->state == FW_PENDING};
    write32(data + 2, update->boot_id);
    data[6] = (uint8_t)uptime;
    data[7] = (uint8_t)(uptime >> 8);
    fw_platform_send(FW_STATUS_ID_BASE + update->node, data, sizeof(data));
}

static void command(struct fw_update *update, const uint8_t *data,
    uint8_t length, uint32_t now_ms)
{
    uint8_t cmd = data[0];
    if (cmd == FW_CMD_PING) {
        if (length == 1) {
            ping(update, now_ms);
        }
        return;
    }
    if (cmd == FW_CMD_CONFIRM) {
        if (length != 5) {
            return;
        }
        uint8_t result = FW_RESULT_BAD_STATE;
        if (read32(data + 1) == update->boot_id &&
            (update->state == FW_READY || update->state == FW_PENDING)) {
            if (update->state == FW_READY || fw_platform_confirm(update->boot_id)) {
                update->state = FW_READY;
                result = FW_RESULT_OK;
            } else {
                result = FW_RESULT_FLASH_ERROR;
            }
        }
        reply(update, cmd, result, update->boot_id);
        return;
    }

    if (update->state == FW_PENDING || update->state == FW_REBOOTING ||
        update->state == FW_ROLLBACK) {
        if (cmd == FW_CMD_BEGIN || cmd == FW_CMD_BLOCK ||
            cmd == FW_CMD_END || cmd == FW_CMD_ABORT) {
            reply(update, cmd, FW_RESULT_BAD_STATE, update->committed);
        }
        return;
    }

    switch (cmd) {
        case FW_CMD_BEGIN:
            if (length != 5) {
                break;
            }
            abort_transfer(update);
            update->expected = read32(data + 1);
            if (update->expected == 0 || !fw_platform_begin(update->expected)) {
                abort_transfer(update);
                reply(update, cmd, FW_RESULT_FLASH_ERROR, 0);
                break;
            }
            update->last_activity_ms = now_ms;
            update->state = FW_RECEIVING;
            reply(update, cmd, FW_RESULT_OK, 0);
            break;

        case FW_CMD_BLOCK: {
            if (update->state != FW_RECEIVING) {
                reply(update, cmd, FW_RESULT_BAD_STATE, update->committed);
                break;
            }
            if (length != 7) {
                break;
            }
            uint32_t offset = read32(data + 1);
            uint16_t size = (uint16_t)data[5] | (uint16_t)data[6] << 8;
            if (offset != update->committed) {
                reply(update, cmd, FW_RESULT_BAD_OFFSET, update->committed);
                break;
            }
            if (size == 0 || size > FW_BLOCK_SIZE ||
                size > update->expected - update->committed) {
                reply(update, cmd, FW_RESULT_BAD_STATE, update->committed);
                break;
            }
            update->block_length = size;
            update->block_used = 0;
            update->next_sequence = 0;
            update->receiving_block = true;
            update->last_activity_ms = now_ms;
            reply(update, cmd, FW_RESULT_OK, update->committed);
            break;
        }

        case FW_CMD_END:
            if (update->state != FW_RECEIVING) {
                reply(update, cmd, FW_RESULT_BAD_STATE, update->committed);
                break;
            }
            if (length != 5) {
                break;
            }
            if (update->receiving_block || update->committed != update->expected) {
                reply(update, cmd, FW_RESULT_BAD_STATE, update->committed);
                break;
            }
            if ((update->crc ^ UINT32_MAX) != read32(data + 1)) {
                reply(update, cmd, FW_RESULT_CRC_ERROR, update->committed);
                abort_transfer(update);
                break;
            }
            if (!fw_platform_finish(update->expected, read32(data + 1))) {
                reply(update, cmd, FW_RESULT_FLASH_ERROR, update->committed);
                abort_transfer(update);
                break;
            }
            reply(update, cmd, FW_RESULT_OK, update->committed);
            update->state = FW_REBOOTING;
            update->reboot_at_ms = now_ms + 1000;
            break;

        case FW_CMD_ABORT:
            if (length == 1) {
                abort_transfer(update);
                reply(update, cmd, FW_RESULT_OK, 0);
            }
            break;
        default:
            break;
    }
}

static void receive_data(struct fw_update *update, const uint8_t *data,
    uint8_t length, uint32_t now_ms)
{
    if (update->state != FW_RECEIVING || !update->receiving_block || length < 2) {
        return;
    }
    uint16_t remaining = update->block_length - update->block_used;
    uint8_t size = remaining < 7 ? (uint8_t)remaining : 7;
    if (data[0] != update->next_sequence || length != size + 1) {
        update->receiving_block = false;
        reply(update, FW_CMD_DATA, FW_RESULT_BAD_SEQUENCE, update->committed);
        return;
    }
    memcpy(update->block + update->block_used, data + 1, size);
    update->block_used += size;
    update->next_sequence++;
    update->last_activity_ms = now_ms;
    if (update->block_used != update->block_length) {
        return;
    }
    update->receiving_block = false;
    if (!fw_platform_write(update->committed, update->block, update->block_length)) {
        reply(update, FW_CMD_DATA, FW_RESULT_FLASH_ERROR, update->committed);
        abort_transfer(update);
        return;
    }
    update->crc = fw_crc32_update(update->crc, update->block, update->block_length);
    update->committed += update->block_length;
    reply(update, FW_CMD_DATA, FW_RESULT_OK, update->committed);
}

bool fw_handle(struct fw_update *update, uint16_t id, const uint8_t *data,
    uint8_t length, bool extended, bool remote, bool fd, uint32_t now_ms)
{
    check_deadline(update, now_ms);
    if (extended || remote || fd || length > 8) {
        return false;
    }
    if (id == FW_CMD_ID_BASE + update->node) {
        if (length) {
            command(update, data, length, now_ms);
        }
        return true;
    }
    if (id == FW_DATA_ID_BASE + update->node) {
        receive_data(update, data, length, now_ms);
        return true;
    }
    return false;
}
