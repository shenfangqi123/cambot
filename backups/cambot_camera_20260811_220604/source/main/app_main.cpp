#include "camera_server.h"
#include "head_classifier.h"
#include "driver/usb_serial_jtag.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "cambot";

typedef struct __attribute__((packed)) {
    char magic[4];
    uint32_t sequence;
    uint32_t payload_size;
    uint16_t width;
    uint16_t height;
} frame_header_t;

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
    ESP_ERROR_CHECK(head_classifier_init());
    usb_serial_jtag_driver_config_t usb_config = {
        .tx_buffer_size = 16384,
        .rx_buffer_size = 256,
    };
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb_config));
    ESP_LOGI(TAG, "USB 96x96 grayscale stream and head classifier ready");

    static uint8_t gray[96 * 96];
    uint32_t sequence = 0;
    while (true) {
        if (camera_capture_gray96(gray, sizeof(gray)) != ESP_OK) continue;

        float head_probability = 0.0f;
        bool has_head = false;
        if (head_classifier_predict(gray, sizeof(gray), &head_probability, &has_head) == ESP_OK) {
            ESP_LOGI(TAG, "head=%s probability=%.3f", has_head ? "yes" : "no",
                     static_cast<double>(head_probability));
        }

        frame_header_t header = {
            .magic = {'C', 'A', 'M', '0'},
            .sequence = sequence++,
            .payload_size = sizeof(gray),
            .width = 96,
            .height = 96,
        };
        if (!usb_write_all(&header, sizeof(header)) || !usb_write_all(gray, sizeof(gray))) {
            vTaskDelay(pdMS_TO_TICKS(20));
        }
    }
}
