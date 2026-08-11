#include "camera_server.h"
#include "head_features.h"
#include "driver/usb_serial_jtag.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "cambot";

typedef struct __attribute__((packed)) {
    char magic[4];
    uint8_t version;
    uint8_t flags;
    uint16_t header_size;
    uint32_t session_id;
    uint32_t sequence;
    uint32_t image_size;
    uint8_t feature_count;
    uint8_t reserved[3];
    uint32_t inference_time_us;
    uint32_t payload_crc32;
} cim1_header_t;

static_assert(sizeof(cim1_header_t) == 32, "unexpected CIM1 header size");

static constexpr uint8_t CIM1_VERSION = 1;
static constexpr uint8_t CIM1_FLAG_INFERENCE_OK = 1;

static uint32_t crc32_ieee_update(uint32_t crc, const uint8_t *data, size_t size)
{
    crc = ~crc;
    for (size_t i = 0; i < size; ++i) {
        crc ^= data[i];
        for (int bit = 0; bit < 8; ++bit) {
            crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
        }
    }
    return ~crc;
}

static bool usb_write_all(const void *data, size_t size)
{
    const uint8_t *cursor = static_cast<const uint8_t *>(data);
    while (size > 0) {
        int written = usb_serial_jtag_write_bytes(cursor, size, pdMS_TO_TICKS(1000));
        if (written <= 0) return false;
        cursor += written;
        size -= written;
    }
    return true;
}

extern "C" void app_main(void)
{
    ESP_ERROR_CHECK(camera_init());
    ESP_ERROR_CHECK(head_features_init());
    usb_serial_jtag_driver_config_t usb_config = {
        .tx_buffer_size = 16384,
        .rx_buffer_size = 256,
    };
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb_config));
    ESP_LOGI(TAG, "USB CIM1 grayscale + 8D feature stream ready");

    static uint8_t gray[96 * 96];
    const uint32_t session_id = esp_random();
    ESP_LOGI(TAG, "CIM1 session=0x%08lx", static_cast<unsigned long>(session_id));
    uint32_t sequence = 0;
    while (true) {
        if (camera_capture_gray96(gray, sizeof(gray)) != ESP_OK) continue;

        int8_t features[HEAD_FEATURE_COUNT] = {};
        const int64_t inference_start = esp_timer_get_time();
        const esp_err_t inference_result =
            head_features_extract(gray, sizeof(gray), features);
        const uint32_t inference_time_us = static_cast<uint32_t>(
            esp_timer_get_time() - inference_start);

        uint32_t payload_crc = crc32_ieee_update(0, gray, sizeof(gray));
        payload_crc = crc32_ieee_update(
            payload_crc, reinterpret_cast<const uint8_t *>(features), sizeof(features));
        cim1_header_t header = {
            .magic = {'C', 'I', 'M', '1'},
            .version = CIM1_VERSION,
            .flags = static_cast<uint8_t>(
                inference_result == ESP_OK ? CIM1_FLAG_INFERENCE_OK : 0),
            .header_size = sizeof(cim1_header_t),
            .session_id = session_id,
            .sequence = sequence,
            .image_size = sizeof(gray),
            .feature_count = HEAD_FEATURE_COUNT,
            .reserved = {0, 0, 0},
            .inference_time_us = inference_time_us,
            .payload_crc32 = payload_crc,
        };
        const bool sent = usb_write_all(&header, sizeof(header)) &&
                          usb_write_all(gray, sizeof(gray)) &&
                          usb_write_all(features, sizeof(features));
        if (!sent) {
            vTaskDelay(pdMS_TO_TICKS(20));
        }
        if (inference_result != ESP_OK) {
            ESP_LOGE(TAG, "inference failed at sequence %lu",
                     static_cast<unsigned long>(sequence));
        } else if ((sequence % 30) == 0) {
            ESP_LOGI(TAG,
                     "seq=%lu inference=%lu us features=[%d,%d,%d,%d,%d,%d,%d,%d]",
                     static_cast<unsigned long>(sequence),
                     static_cast<unsigned long>(inference_time_us), features[0], features[1],
                     features[2], features[3], features[4], features[5], features[6],
                     features[7]);
        }
        ++sequence;
    }
}
