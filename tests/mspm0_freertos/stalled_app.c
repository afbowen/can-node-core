/* Deliberate hardware-test image. Never use as a normal application.
 * The application suspends after its first progress report. The independent
 * updater task still runs, but must stop feeding WWDT0 when progress expires.
 */
#include "FreeRTOS.h"
#include "task.h"
#include "freertos.h"

static void stalled_application(void *argument)
{
    (void)argument;
    fw_app_progress();
    vTaskSuspend(NULL);
    for (;;) { vTaskDelay(1); } /* Remain unhealthy even if unexpectedly resumed. */
}

int main(void)
{
    static StaticTask_t control;
    static StackType_t stack[256];
    if (!fw_start()) { fw_assert_failed(); }
    if (!xTaskCreateStatic(stalled_application, "Stalled app", 256, NULL,
            tskIDLE_PRIORITY + 1, stack, &control)) {
        fw_assert_failed();
    }
    vTaskStartScheduler();
    fw_assert_failed();
    for (;;) { }
}
