#pragma once

#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif
#include <stddef.h>
#include <stdint.h>

esp_err_t camera_init(void);
esp_err_t camera_server_start(void);
esp_err_t camera_capture_gray96(uint8_t *output, size_t output_size);

#ifdef __cplusplus
}
#endif
