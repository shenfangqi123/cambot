#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"

esp_err_t head_classifier_init(void);
esp_err_t head_classifier_predict(const uint8_t *gray96, size_t size,
                                  float *head_probability, bool *has_head);
