#include "FreeRTOS.h"
#include "task.h"
#include "freertos.h"

static void echo_task(void *argument)
{
    (void)argument;
    for (;;) {
        struct fw_can_frame frame;
        if (fw_can_receive(&frame, 20) && frame.id == 0x500 && frame.length == 8) {
            frame.id = 0x501;
            if (!fw_can_send(&frame)) { fw_assert_failed(); }
        }
        fw_app_progress();
    }
}

int main(void)
{
    static StaticTask_t echo_control;
    static StackType_t echo_stack[256];
    if (!fw_start()) { fw_assert_failed(); }
    if (!xTaskCreateStatic(echo_task, "Application", 256, NULL,
            tskIDLE_PRIORITY + 1, echo_stack, &echo_control)) {
        fw_assert_failed();
    }
    vTaskStartScheduler();
    fw_assert_failed();
    for (;;) { }
}
