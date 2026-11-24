#include "FreeRTOS.h"
uint32_t xTaskGetTickCount(void);
void vTaskDelay(uint32_t ticks);
TaskHandle_t xTaskCreateStatic(void (*entry)(void *), const char *name,
    uint32_t words, void *argument, unsigned priority, StackType_t *stack,
    StaticTask_t *control);
