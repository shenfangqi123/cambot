#include "camera_server.h"
#include "head_features.h"
#include <cstring>
#include "driver/gpio.h"
#include "driver/usb_serial_jtag.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "cambot";
static constexpr gpio_num_t HEAD_LED_GPIO = GPIO_NUM_14;

static void head_led_startup_test(void)
{
    const gpio_config_t config = {
        .pin_bit_mask = 1ULL << HEAD_LED_GPIO,
        .mode = GPIO_MODE_OUTPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    ESP_ERROR_CHECK(gpio_config(&config));
    ESP_ERROR_CHECK(gpio_set_level(HEAD_LED_GPIO, 0));

    ESP_LOGI(TAG, "GPIO14 LED startup test: three flashes");
    for (int flash = 0; flash < 3; ++flash) {
        ESP_ERROR_CHECK(gpio_set_level(HEAD_LED_GPIO, 1));
        vTaskDelay(pdMS_TO_TICKS(500));
        ESP_ERROR_CHECK(gpio_set_level(HEAD_LED_GPIO, 0));
        vTaskDelay(pdMS_TO_TICKS(500));
    }
}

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

typedef struct __attribute__((packed)) {
    cim1_header_t header;
    uint8_t image[HEAD_FEATURE_IMAGE_BYTES];
    int8_t features[HEAD_FEATURE_COUNT];
} cim1_packet_t;

static_assert(sizeof(cim1_packet_t) == 32 + HEAD_FEATURE_IMAGE_BYTES + HEAD_FEATURE_COUNT,
              "unexpected CIM1 packet size");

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
    // write_bytes() only copies into the software TX ring buffer.  Do not start
    // producing the next frame until the complete packet has reached the host.
    return usb_serial_jtag_wait_tx_done(pdMS_TO_TICKS(1000)) == ESP_OK;
}

extern "C" void app_main(void)
{
    head_led_startup_test();
    ESP_ERROR_CHECK(camera_init());
    ESP_ERROR_CHECK(head_features_init());
    usb_serial_jtag_driver_config_t usb_config = {
        .tx_buffer_size = 16384,
        .rx_buffer_size = 256,
    };
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb_config));
    ESP_LOGI(TAG, "USB CIM1 grayscale + 8D feature stream ready");

    static cim1_packet_t packet;
    const uint32_t session_id = esp_random();
    ESP_LOGI(TAG, "CIM1 session=0x%08lx", static_cast<unsigned long>(session_id));
    uint32_t sequence = 0;
    while (true) {
        if (camera_capture_gray96(packet.image, sizeof(packet.image)) != ESP_OK) continue;

        memset(packet.features, 0, sizeof(packet.features));
        const int64_t inference_start = esp_timer_get_time();
        const esp_err_t inference_result =
            head_features_extract(packet.image, sizeof(packet.image), packet.features);
        const uint32_t inference_time_us = static_cast<uint32_t>(
            esp_timer_get_time() - inference_start);

        uint32_t payload_crc = crc32_ieee_update(0, packet.image, sizeof(packet.image));
        payload_crc = crc32_ieee_update(
            payload_crc, reinterpret_cast<const uint8_t *>(packet.features),
            sizeof(packet.features));
        packet.header = {
            .magic = {'C', 'I', 'M', '1'},
            .version = CIM1_VERSION,
            .flags = static_cast<uint8_t>(
                inference_result == ESP_OK ? CIM1_FLAG_INFERENCE_OK : 0),
            .header_size = sizeof(cim1_header_t),
            .session_id = session_id,
            .sequence = sequence,
            .image_size = sizeof(packet.image),
            .feature_count = HEAD_FEATURE_COUNT,
            .reserved = {0, 0, 0},
            .inference_time_us = inference_time_us,
            .payload_crc32 = payload_crc,
        };
        const bool sent = usb_write_all(&packet, sizeof(packet));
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
                     static_cast<unsigned long>(inference_time_us), packet.features[0],
                     packet.features[1], packet.features[2], packet.features[3],
                     packet.features[4], packet.features[5], packet.features[6],
                     packet.features[7]);
        }
        ++sequence;
    }
}
