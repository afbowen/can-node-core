#ifndef TEST_FREERTOS_H
#define TEST_FREERTOS_H
#include <stdint.h>
#define configTICK_RATE_HZ 1000
#define TICK_TYPE_WIDTH_32_BITS 32
#define configTICK_TYPE_WIDTH_IN_BITS 32
#define configUSE_TICKLESS_IDLE 0
#define configSUPPORT_STATIC_ALLOCATION 1
#define configIDLE_TASK_STACK_DEPTH 128
#define tskIDLE_PRIORITY 0
#define pdPASS 1
#define pdMS_TO_TICKS(ms) (ms)
#define taskENTER_CRITICAL() ((void)0)
#define taskEXIT_CRITICAL() ((void)0)
#define taskDISABLE_INTERRUPTS() ((void)0)
typedef uint32_t StackType_t;
typedef uint32_t configSTACK_DEPTH_TYPE;
typedef struct { unsigned unused; } StaticTask_t;
typedef void *TaskHandle_t;
#endif
