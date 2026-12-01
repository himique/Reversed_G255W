/*
 * Автоматически синтезированный Bare-Metal HAL (STA2062)
 * Проанализировано узлов: 42
 */
#include <stdint.h>

/* === 1. ПИТАНИЕ, КЛОКИ И LCD === */
/* Ошибка генерации: HTTP 400: {"error":"request (4901 tokens) exceeds the available context size (4096 tokens), try increasing it"} */

/* === 2. ДРАЙВЕР GPIO === */
/* Ошибка генерации: HTTP 400: {"error":"request (6536 tokens) exceeds the available context size (4096 tokens), try increasing it"} */

/* === 3. ТАЧСКРИН TSC2046 === */
#include <stdint.h>

// Адреса регистров TSC2046
#define TSC2046_REG_CONFIG1 0x10000000 // Адрес конфигурационного регистра 1
#define TSC2046_REG_CONFIG2 0x10000004 // Адрес конфигурационного регистра 2
#define TSC2046_REG_X_MSB 0x10000008   // Адрес регистра X MSB
#define TSC2046_REG_X_LSB 0x1000000C   // Адрес регистра X LSB
#define TSC2046_REG_Y_MSB 0x10000010   // Адрес регистра Y MSB
#define TSC2046_REG_Y_LSB 0x10000014   // Адрес регистра Y LSB

// Функция инициализации дисплея
void touch_init(uint8_t bit5) {
    // Установка конфигурационного регистра 1
    uint32_t config1 = 0x00000000; // Начальное значение конфигурационного регистра 1
    if (bit5 == 0) {
        // Установка конфигурации для Bank3 (121, 122, 123, 106)
        config1 = 0x00000001; // Пример значения для Bank3
    } else {
        // Установка конфигурации для Bank1/2 (44, 47, 62, 81)
        config1 = 0x00000002; // Пример значения для Bank1/2
    }
    // Запись значения в регистр конфигурации 1
    *reinterpret_cast<uint32_t*>(TSC2046_REG_CONFIG1) = config1;
}

// Функция чтения осей
void touch_read_axis(uint8_t cmd, uint16_t* x, uint16_t* y) {
    // Чтение значения из регистра конфигурации 2
    uint32_t config2 = *reinterpret_cast<uint32_t*>(TSC2046_REG_CONFIG2);
    // Установка команды для чтения осей
    config2 &= ~0x00000003; // Очистка битов 0-1
    config2 |= (cmd & 0x00000003); // Установка команды
    *reinterpret_cast<uint32_t*>(TSC2046_REG_CONFIG2) = config2;

    // Чтение значений осей X и Y
    *x = *reinterpret_cast<uint16_t*>(TSC2046_REG_X_LSB);
    *y = *reinterpret_cast<uint16_t*>(TSC2046_REG_Y_LSB);
}

