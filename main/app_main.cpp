#include "camera_server.h"
#include "head_classifier.h"
#include <cstdio>
#include "driver/usb_serial_jtag.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "led_strip.h"

static const char *TAG = "cambot";
static constexpr int HEAD_LED_GPIO = 48;
static constexpr size_t HEAD_IMAGE_BYTES = 96 * 96;
static constexpr size_t HEAD_SMOOTHING_FRAMES = 3;
static constexpr float HEAD_THRESHOLD = 0.5f;
static led_strip_handle_t s_head_led;

static void head_led_set(bool on)
{
    if (on) {
        ESP_ERROR_CHECK(led_strip_set_pixel(s_head_led, 0, 0, 32, 0));
        ESP_ERROR_CHECK(led_strip_refresh(s_head_led));
    } else {
        ESP_ERROR_CHECK(led_strip_clear(s_head_led));
    }
}

static void head_led_init_and_startup_test(void)
{
    const led_strip_config_t strip_config = {
        .strip_gpio_num = HEAD_LED_GPIO,
        .max_leds = 1,
    };
    const led_strip_rmt_config_t rmt_config = {
        .resolution_hz = 10 * 1000 * 1000,
        .flags = {.with_dma = false},
    };
    ESP_ERROR_CHECK(led_strip_new_rmt_device(&strip_config, &rmt_config, &s_head_led));
    head_led_set(false);

    ESP_LOGI(TAG, "GPIO48 onboard WS2812 startup test: three green flashes");
    for (int flash = 0; flash < 3; ++flash) {
        head_led_set(true);
        vTaskDelay(pdMS_TO_TICKS(500));
        head_led_set(false);
        vTaskDelay(pdMS_TO_TICKS(500));
    }
}

extern "C" void app_main(void)
{
    head_led_init_and_startup_test();
    ESP_ERROR_CHECK(camera_init());
    ESP_ERROR_CHECK(head_classifier_init());
    usb_serial_jtag_driver_config_t usb_config = {
        .tx_buffer_size = 2048,
        .rx_buffer_size = 256,
    };
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb_config));
    ESP_LOGI(TAG, "digital head classifier ready; GPIO14 uses 3-frame mean");

    static uint8_t image[HEAD_IMAGE_BYTES];
    float probability_window[HEAD_SMOOTHING_FRAMES] = {};
    float probability_sum = 0.0f;
    size_t probability_count = 0;
    size_t probability_index = 0;
    bool led_on = false;
    uint32_t sequence = 0;
    while (true) {
        if (camera_capture_gray96(image, sizeof(image)) != ESP_OK) {
            ESP_LOGE(TAG, "camera capture failed at sequence %lu",
                     static_cast<unsigned long>(sequence));
            probability_sum = 0.0f;
            probability_count = 0;
            probability_index = 0;
            if (led_on) {
                head_led_set(false);
                led_on = false;
            }
            vTaskDelay(pdMS_TO_TICKS(20));
            continue;
        }

        float head_probability = 0.0f;
        bool has_head = false;
        const int64_t inference_start = esp_timer_get_time();
        const esp_err_t inference_result =
            head_classifier_predict(image, sizeof(image), &head_probability, &has_head);
        const uint32_t inference_time_us = static_cast<uint32_t>(
            esp_timer_get_time() - inference_start);

        if (inference_result != ESP_OK) {
            ESP_LOGE(TAG, "inference failed at sequence %lu",
                     static_cast<unsigned long>(sequence));
            probability_sum = 0.0f;
            probability_count = 0;
            probability_index = 0;
            if (led_on) {
                head_led_set(false);
                led_on = false;
            }
        } else {
            probability_sum -= probability_window[probability_index];
            probability_window[probability_index] = head_probability;
            probability_sum += head_probability;
            probability_index = (probability_index + 1) % HEAD_SMOOTHING_FRAMES;
            if (probability_count < HEAD_SMOOTHING_FRAMES) ++probability_count;

            const float mean_probability = probability_sum / probability_count;
            const bool next_led_on =
                probability_count == HEAD_SMOOTHING_FRAMES &&
                mean_probability >= HEAD_THRESHOLD;
            const bool led_changed = next_led_on != led_on;
            if (led_changed) {
                head_led_set(next_led_on);
                led_on = next_led_on;
            }

            if ((sequence % 10) == 0 || led_changed) {
            ESP_LOGI(TAG,
                     "seq=%lu probability=%.3f mean3=%.3f led=%s inference=%lu us",
                     static_cast<unsigned long>(sequence),
                     static_cast<double>(head_probability),
                     static_cast<double>(mean_probability), led_on ? "ON" : "OFF",
                     static_cast<unsigned long>(inference_time_us));
            char line[128];
            const int line_size = snprintf(
                line, sizeof(line),
                "seq=%lu probability=%.3f mean3=%.3f led=%s inference=%lu us\r\n",
                static_cast<unsigned long>(sequence),
                static_cast<double>(head_probability),
                static_cast<double>(mean_probability), led_on ? "ON" : "OFF",
                static_cast<unsigned long>(inference_time_us));
            if (line_size > 0) {
                usb_serial_jtag_write_bytes(line, static_cast<size_t>(line_size),
                                            pdMS_TO_TICKS(100));
            }
            }
        }
        ++sequence;
        // TFLM inference is CPU-bound. Yield after every frame so the idle task
        // can service the task watchdog even when no USB consumer is attached.
        vTaskDelay(pdMS_TO_TICKS(10));
    }
}
