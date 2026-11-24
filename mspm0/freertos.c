#include "FreeRTOS.h"
#include "task.h"
#include "queue.h"
#include "ti_msp_dl_config.h"
#include "freertos.h"
#include "application_driver.h"
#include "hardware.h"
#include "mspm0.h"

#if configTICK_RATE_HZ != 1000 || configTICK_TYPE_WIDTH_IN_BITS != TICK_TYPE_WIDTH_32_BITS
#error "This adapter requires 32-bit, 1 ms ticks"
#endif
#if configUSE_TICKLESS_IDLE != 0 || configSUPPORT_STATIC_ALLOCATION != 1
#error "This adapter requires static allocation and tickless idle disabled"
#endif

#define CAN_QUEUE_LENGTH 8
#define SERVICE_STACK_WORDS 1024

static StaticQueue_t rx_control, tx_control;
static uint8_t rx_storage[CAN_QUEUE_LENGTH * sizeof(struct fw_can_frame)];
static uint8_t tx_storage[CAN_QUEUE_LENGTH * sizeof(struct fw_can_frame)];
static QueueHandle_t app_rx, app_tx;
static StaticTask_t service_control;
static StackType_t service_stack[SERVICE_STACK_WORDS];
static bool started;

uint32_t hw_millis(void) { return (uint32_t)xTaskGetTickCount(); }
void fw_driver_wait(void) { vTaskDelay(1); }

static void service_task(void *argument)
{
    (void)argument;
    /* Scheduler owns SysTick before clock/CAN setup, so startup time is counted.
     * SysConfig must preserve the CPU clock specified by configCPU_CLOCK_HZ.
     */
    fw_board_can_init();
    for (;;) {
        fw_service_poll(hw_millis());
        struct fw_can_frame frame;
        bool infrastructure_received = false;
        for (unsigned i = 0; i < 32 && fw_driver_receive(&frame); ++i) {
            if (fw_service_handle(&frame, hw_millis())) {
                infrastructure_received = true;
            } else if (xQueueSend(app_rx, &frame, 0) != pdPASS) {
                fw_service_fail();
            }
        }
        /* Update replies are sent directly by this same owner during RX. Send
         * at most one app frame per pass, only when its hardware buffer is free.
         */
        bool app_pending = xQueuePeek(app_tx, &frame, 0) == pdPASS;
        if (fw_service_watchdog_allowed(hw_millis()) && app_pending &&
            fw_driver_try_send(&frame)) {
            xQueueReceive(app_tx, &frame, 0);
        }
        fw_service_heartbeat(hw_millis(), !infrastructure_received && !app_pending);
        vTaskDelay(1);
    }
}

bool fw_start(void)
{
    if (started) { return false; }
    hw_early_init();
    if (SCB->VTOR != FW_BOOT_SIZE) { return false; }
    struct boot_handoff handoff = {
        HANDOFF->magic, HANDOFF->boot_id, HANDOFF->inverse_id,
        HANDOFF->slot, HANDOFF->stage
    };
    if (!fw_service_init(&handoff, 0)) { return false; }
    app_rx = xQueueCreateStatic(CAN_QUEUE_LENGTH, sizeof(struct fw_can_frame),
        rx_storage, &rx_control);
    app_tx = xQueueCreateStatic(CAN_QUEUE_LENGTH, sizeof(struct fw_can_frame),
        tx_storage, &tx_control);
    if (!app_rx || !app_tx || !xTaskCreateStatic(service_task, "CAN update",
            SERVICE_STACK_WORDS, NULL, tskIDLE_PRIORITY + 2,
            service_stack, &service_control)) {
        fw_service_fail();
        return false;
    }
    started = true;
    return true;
}

void fw_app_progress(void)
{
    taskENTER_CRITICAL();
    fw_service_app_progress(hw_millis());
    taskEXIT_CRITICAL();
}

bool fw_can_send(const struct fw_can_frame *frame)
{
    if (!started || !frame || frame->id > 0x7ff || frame->length > 8 ||
        fw_service_reserved_id(frame->id)) {
        return false;
    }
    return xQueueSend(app_tx, frame, 0) == pdPASS;
}

bool fw_can_receive(struct fw_can_frame *frame, uint32_t timeout_ms)
{
    if (!started || !frame) { return false; }
    return xQueueReceive(app_rx, frame, pdMS_TO_TICKS(timeout_ms)) == pdPASS;
}

void fw_assert_failed(void)
{
    taskDISABLE_INTERRUPTS();
    fw_service_fail();
    hw_reboot();
    for (;;) { }
}

void vApplicationStackOverflowHook(TaskHandle_t task, char *name)
{
    (void)task;
    (void)name;
    fw_assert_failed();
}

void vApplicationMallocFailedHook(void) { fw_assert_failed(); }

void vApplicationGetIdleTaskMemory(StaticTask_t **control, StackType_t **stack,
    configSTACK_DEPTH_TYPE *depth)
{
    static StaticTask_t idle_control;
    static StackType_t idle_stack[configIDLE_TASK_STACK_DEPTH];
    *control = &idle_control;
    *stack = idle_stack;
    *depth = configIDLE_TASK_STACK_DEPTH;
}
