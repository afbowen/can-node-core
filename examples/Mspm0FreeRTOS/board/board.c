/* Existing Amiga hardware, not a TCU pin configuration. */
#include "ti_msp_dl_config.h"
#include "application_driver.h"

void fw_board_safe_init(void)
{
    DL_GPIO_reset(GPIOA);
    DL_GPIO_reset(GPIOB);
    DL_GPIO_enablePower(GPIOA);
    DL_GPIO_enablePower(GPIOB);
    delay_cycles(16);
    DL_GPIO_clearPins(GPIOA, DL_GPIO_PIN_24);
    DL_GPIO_clearPins(GPIOB, DL_GPIO_PIN_2 | DL_GPIO_PIN_3 | DL_GPIO_PIN_4 | DL_GPIO_PIN_5);
    DL_GPIO_initDigitalOutput(IOMUX_PINCM54);
    for (unsigned pin = IOMUX_PINCM15; pin <= IOMUX_PINCM18; ++pin) {
        DL_GPIO_initDigitalOutput(pin);
    }
    DL_GPIO_enableOutput(GPIOA, DL_GPIO_PIN_24);
    DL_GPIO_enableOutput(GPIOB, DL_GPIO_PIN_2 | DL_GPIO_PIN_3 | DL_GPIO_PIN_4 | DL_GPIO_PIN_5);
}

void fw_board_can_init(void) { SYSCFG_DL_init(); }
