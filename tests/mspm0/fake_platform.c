/* Test backend only. This file cannot touch hardware. */
#include "protocol.h"
#include <string.h>

static struct fw_update target;
static uint8_t staged[8192];
static uint8_t response[8];
static uint8_t response_size;
static uint16_t response_id;
static uint32_t writes, reboots, rollbacks, confirmations, feeds, now;
static bool fail_write, fail_finish, fail_confirm;

void test_init(uint8_t node, uint32_t boot_id, bool pending, uint32_t started)
{
    fw_init(&target, node, boot_id, pending, started);
    response_size = 0;
    writes = reboots = rollbacks = confirmations = feeds = 0;
    fail_write = fail_finish = fail_confirm = false;
    now = started;
}
void test_time(uint32_t value) { now = value; fw_poll(&target, now); }
bool test_frame(uint16_t id, const uint8_t *data, uint8_t size, bool extended,
    bool remote, bool fd)
{
    return fw_handle(&target, id, data, size, extended, remote, fd, now);
}
uint8_t test_response(uint8_t *data)
{
    uint8_t size = response_size;
    memcpy(data, response, size);
    response_size = 0;
    return size;
}
uint32_t test_writes(void) { return writes; }
uint16_t test_reply_id(void) { return response_id; }
uint32_t test_reboots(void) { return reboots; }
uint32_t test_rollbacks(void) { return rollbacks; }
uint32_t test_confirmations(void) { return confirmations; }
uint32_t test_feeds(void) { return feeds; }
uint32_t test_committed(void) { return target.committed; }
unsigned test_state(void) { return target.state; }
void test_failures(bool write, bool finish, bool confirm)
{ fail_write = write; fail_finish = finish; fail_confirm = confirm; }
void test_read(uint32_t offset, uint8_t *data, uint16_t size)
{ memcpy(data, staged + offset, size); }

bool fw_platform_begin(uint32_t size)
{
    if (size > sizeof(staged)) { return false; }
    memset(staged, 0xff, sizeof(staged));
    return true;
}
bool fw_platform_write(uint32_t offset, const uint8_t *data, uint16_t size)
{
    if (fail_write || offset + size > sizeof(staged)) { return false; }
    memcpy(staged + offset, data, size);
    writes++;
    return true;
}
bool fw_platform_finish(uint32_t size, uint32_t crc)
{
    return !fail_finish && size <= sizeof(staged) &&
        (fw_crc32_update(UINT32_MAX, staged, size) ^ UINT32_MAX) == crc;
}
void fw_platform_abort(void) { }
bool fw_platform_confirm(uint32_t boot_id)
{
    (void)boot_id;
    if (fail_confirm) { return false; }
    confirmations++;
    return true;
}
void fw_platform_reboot(bool rollback)
{ if (rollback) { rollbacks++; } else { reboots++; } }
void fw_platform_watchdog_feed(void) { feeds++; }
void fw_platform_send(uint16_t id, const uint8_t *data, uint8_t size)
{
    response_id = id;
    memcpy(response, data, size);
    response_size = size;
}
