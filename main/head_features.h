#pragma once

#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"

static constexpr size_t HEAD_FEATURE_COUNT = 8;
static constexpr size_t HEAD_FEATURE_IMAGE_BYTES = 96 * 96;

esp_err_t head_features_init(void);

esp_err_t head_features_extract(const uint8_t *gray96, size_t image_size,
                                int8_t features[HEAD_FEATURE_COUNT]);
