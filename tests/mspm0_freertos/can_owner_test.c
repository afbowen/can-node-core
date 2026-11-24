/* Run one iteration of the actual CAN-owner task with bounded fake queues/I/O.
 * The separate flash-model tests exercise the real service/backend/protocol.
 */
#include <assert.h>
#include <setjmp.h>
#include <string.h>
#include "../../mspm0/freertos.c"

static jmp_buf task_exit;
static bool healthy, tx_busy, heartbeat_idle;
static unsigned rx_count, rx_used, attempted_count, accepted_count;
static struct fw_can_frame incoming[40];
static uint16_t attempted[40], accepted[40];

QueueHandle_t xQueueCreateStatic(unsigned length, unsigned item_size,
    uint8_t *storage, StaticQueue_t *control)
{
    *control = (StaticQueue_t){storage, length, item_size, 0, 0};
    return control;
}

int xQueueSend(QueueHandle_t queue, const void *item, uint32_t timeout)
{
    assert(timeout == 0);
    if (queue->used == queue->length) { return 0; }
    unsigned index = (queue->first + queue->used++) % queue->length;
    memcpy(queue->storage + index * queue->item_size, item, queue->item_size);
    return pdPASS;
}

int xQueuePeek(QueueHandle_t queue, void *item, uint32_t timeout)
{
    assert(timeout == 0);
    if (!queue->used) { return 0; }
    memcpy(item, queue->storage + queue->first * queue->item_size, queue->item_size);
    return pdPASS;
}

int xQueueReceive(QueueHandle_t queue, void *item, uint32_t timeout)
{
    if (xQueuePeek(queue, item, timeout) != pdPASS) { return 0; }
    queue->first = (queue->first + 1) % queue->length;
    queue->used--;
    return pdPASS;
}

uint32_t xTaskGetTickCount(void) { return 1000; }
void vTaskDelay(uint32_t ticks) { assert(ticks == 1); longjmp(task_exit, 1); }
void fw_board_can_init(void) { }
void fw_service_poll(uint32_t now) { assert(now == 1000); }
void fw_service_fail(void) { healthy = false; }
bool fw_service_watchdog_allowed(uint32_t now) { (void)now; return healthy; }
bool fw_service_reserved_id(uint16_t id)
{
    return (id >= 0x600 && id <= 0x61f) || (id >= 0x640 && id <= 0x65f) ||
        (id >= 0x680 && id <= 0x69f) || (id >= 0x6c0 && id <= 0x6df);
}

bool fw_driver_try_send(const struct fw_can_frame *frame)
{
    attempted[attempted_count++] = frame->id;
    if (tx_busy) { return false; }
    accepted[accepted_count++] = frame->id;
    tx_busy = true;
    return true;
}

bool fw_driver_receive(struct fw_can_frame *frame)
{
    if (rx_used == rx_count) { return false; }
    *frame = incoming[rx_used++];
    return true;
}

bool fw_service_handle(const struct fw_can_frame *frame, uint32_t now)
{
    (void)now;
    if (!fw_service_reserved_id(frame->id)) { return false; }
    struct fw_can_frame reply = {.id = 0x681, .length = 8};
    fw_driver_try_send(&reply);
    return true;
}

void fw_service_heartbeat(uint32_t now, bool idle)
{
    (void)now;
    heartbeat_idle = idle;
    if (idle && healthy) {
        struct fw_can_frame hb = {.id = 0x6c1, .length = 8};
        fw_driver_try_send(&hb);
    }
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    healthy = started = true;
    app_rx = xQueueCreateStatic(CAN_QUEUE_LENGTH, sizeof(struct fw_can_frame), rx_storage, &rx_control);
    app_tx = xQueueCreateStatic(CAN_QUEUE_LENGTH, sizeof(struct fw_can_frame), tx_storage, &tx_control);
    struct fw_can_frame echo = {.id = 0x501, .length = 8};
    if (!strcmp(argv[1], "queue")) {
        for (unsigned i = 0; i < CAN_QUEUE_LENGTH; ++i) { assert(fw_can_send(&echo)); }
        assert(!fw_can_send(&echo));
        for (unsigned base = 0x600; base <= 0x6c0; base += 0x40) {
            echo.id = base + 1;
            assert(!fw_can_send(&echo));
        }
        assert(app_tx->used == CAN_QUEUE_LENGTH);
        return 0;
    }
    if (!strcmp(argv[1], "reply") || !strcmp(argv[1], "application")) {
        assert(fw_can_send(&echo));
    }
    if (!strcmp(argv[1], "reply")) { incoming[rx_count++].id = 0x601; }
    if (!strcmp(argv[1], "burst")) {
        while (rx_count < 33) { incoming[rx_count++].id = 0x601; }
    }
    if (!strcmp(argv[1], "busy")) { tx_busy = true; }
    if (!strcmp(argv[1], "overflow")) {
        while (rx_count < 9) { incoming[rx_count++].id = 0x500; }
    }
    if (setjmp(task_exit) == 0) { service_task(NULL); }
    if (!strcmp(argv[1], "reply")) {
        assert(accepted_count == 1 && accepted[0] == 0x681);
        assert(attempted_count == 2 && attempted[1] == 0x501);
        assert(app_tx->used == 1 && !heartbeat_idle);
    } else if (!strcmp(argv[1], "application")) {
        assert(accepted_count == 1 && accepted[0] == 0x501);
        assert(app_tx->used == 0 && !heartbeat_idle);
    } else if (!strcmp(argv[1], "burst")) {
        assert(rx_used == 32 && !heartbeat_idle);
        assert(accepted_count == 1 && accepted[0] == 0x681);
    } else if (!strcmp(argv[1], "busy")) {
        assert(heartbeat_idle && accepted_count == 0 && attempted[0] == 0x6c1);
        assert(app_tx->used == 0);
    } else if (!strcmp(argv[1], "overflow")) {
        assert(!healthy && accepted_count == 0 && app_rx->used == CAN_QUEUE_LENGTH);
    } else {
        assert(!strcmp(argv[1], "idle"));
        assert(heartbeat_idle && accepted_count == 1 && accepted[0] == 0x6c1);
    }
    return 0;
}
