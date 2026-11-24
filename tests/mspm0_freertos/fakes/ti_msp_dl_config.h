/* This test never calls fw_start() or accesses hardware addresses. */
#include <stdint.h>
struct test_scb { uint32_t VTOR; };
extern struct test_scb *SCB;
