#include "FreeRTOS.h"
typedef struct {
    uint8_t *storage;
    unsigned length, item_size, used, first;
} StaticQueue_t;
typedef StaticQueue_t *QueueHandle_t;
QueueHandle_t xQueueCreateStatic(unsigned length, unsigned item_size,
    uint8_t *storage, StaticQueue_t *control);
int xQueueSend(QueueHandle_t queue, const void *item, uint32_t timeout);
int xQueuePeek(QueueHandle_t queue, void *item, uint32_t timeout);
int xQueueReceive(QueueHandle_t queue, void *item, uint32_t timeout);
