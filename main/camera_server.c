#include "camera_server.h"

#include <stdio.h>
#include <stdlib.h>

#include "esp_camera.h"
#include "esp_check.h"
#include "esp_http_server.h"
#include "esp_log.h"
#include "img_converters.h"

static const char *TAG = "camera_server";
static httpd_handle_t s_httpd;

static const char INDEX_HTML[] =
    "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
    "<meta name='viewport' content='width=device-width,initial-scale=1'>"
    "<title>Cambot Camera</title><style>body{margin:0;background:#111;color:#eee;"
    "font-family:system-ui;text-align:center}h1{font-size:1.25rem}img{width:min(100%,960px);"
    "height:auto;background:#222}small{color:#aaa}</style></head><body>"
    "<h1>ESP32-S3 · 96×96 灰度预览</h1><canvas id='v' width='96' height='96' "
    "style='width:min(90vw,480px);image-rendering:pixelated'></canvas>"
    "<p><a href='/capture'>JPEG</a> · <a href='/capture.pgm'>PGM</a> · "
    "<a href='/gray'>RAW</a></p><small>/gray 是 9216 字节的 uint8 灰度张量</small>"
    "<script>const c=document.querySelector('#v'),x=c.getContext('2d'),im=x.createImageData(96,96);"
    "async function f(){try{let b=new Uint8Array(await(await fetch('/gray',{cache:'no-store'})).arrayBuffer());"
    "for(let i=0;i<9216;i++){let p=i*4,v=b[i];im.data[p]=im.data[p+1]=im.data[p+2]=v;im.data[p+3]=255}"
    "x.putImageData(im,0,0)}catch(e){}setTimeout(f,100)}f()</script></body></html>";

esp_err_t camera_init(void)
{
    camera_config_t config = {
        .pin_pwdn = CONFIG_CAMBOT_CAM_PIN_PWDN,
        .pin_reset = CONFIG_CAMBOT_CAM_PIN_RESET,
        .pin_xclk = CONFIG_CAMBOT_CAM_PIN_XCLK,
        .pin_sccb_sda = CONFIG_CAMBOT_CAM_PIN_SIOD,
        .pin_sccb_scl = CONFIG_CAMBOT_CAM_PIN_SIOC,
        .pin_d7 = CONFIG_CAMBOT_CAM_PIN_D7,
        .pin_d6 = CONFIG_CAMBOT_CAM_PIN_D6,
        .pin_d5 = CONFIG_CAMBOT_CAM_PIN_D5,
        .pin_d4 = CONFIG_CAMBOT_CAM_PIN_D4,
        .pin_d3 = CONFIG_CAMBOT_CAM_PIN_D3,
        .pin_d2 = CONFIG_CAMBOT_CAM_PIN_D2,
        .pin_d1 = CONFIG_CAMBOT_CAM_PIN_D1,
        .pin_d0 = CONFIG_CAMBOT_CAM_PIN_D0,
        .pin_vsync = CONFIG_CAMBOT_CAM_PIN_VSYNC,
        .pin_href = CONFIG_CAMBOT_CAM_PIN_HREF,
        .pin_pclk = CONFIG_CAMBOT_CAM_PIN_PCLK,
        .xclk_freq_hz = 20000000,
        .ledc_timer = LEDC_TIMER_0,
        .ledc_channel = LEDC_CHANNEL_0,
        .pixel_format = PIXFORMAT_RGB565,
        .frame_size = FRAMESIZE_QVGA,
        .jpeg_quality = 12,
        .fb_count = 1,
        .fb_location = CAMERA_FB_IN_PSRAM,
        .grab_mode = CAMERA_GRAB_WHEN_EMPTY,
    };

    esp_err_t err = esp_camera_init(&config);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "camera init failed: %s (check model pin mapping and PSRAM)",
                 esp_err_to_name(err));
        return err;
    }
    sensor_t *sensor = esp_camera_sensor_get();
    ESP_LOGI(TAG, "camera detected, PID=0x%02x", sensor->id.PID);
    return ESP_OK;
}

static esp_err_t index_handler(httpd_req_t *req)
{
    httpd_resp_set_type(req, "text/html; charset=utf-8");
    return httpd_resp_send(req, INDEX_HTML, HTTPD_RESP_USE_STRLEN);
}

static esp_err_t capture_handler(httpd_req_t *req)
{
    camera_fb_t *fb = esp_camera_fb_get();
    if (!fb) {
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "capture failed");
        return ESP_FAIL;
    }
    uint8_t *jpg = NULL;
    size_t jpg_len = 0;
    if (!frame2jpg(fb, 80, &jpg, &jpg_len)) {
        esp_camera_fb_return(fb);
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "JPEG conversion failed");
        return ESP_FAIL;
    }
    esp_camera_fb_return(fb);
    httpd_resp_set_type(req, "image/jpeg");
    httpd_resp_set_hdr(req, "Content-Disposition", "inline; filename=capture.jpg");
    esp_err_t err = httpd_resp_send(req, (const char *)jpg, jpg_len);
    free(jpg);
    return err;
}

static void frame_to_gray96_row(const camera_fb_t *fb, size_t output_y, uint8_t gray[96])
{
    size_t source_y = output_y * 240 / 96;
    for (size_t x = 0; x < 96; ++x) {
        size_t source_x = 40 + x * 240 / 96;
        size_t pos = (source_y * 320 + source_x) * 2;
        uint16_t pixel = ((uint16_t)fb->buf[pos] << 8) | fb->buf[pos + 1];
        uint8_t r = ((pixel >> 11) & 0x1f) * 255 / 31;
        uint8_t g = ((pixel >> 5) & 0x3f) * 255 / 63;
        uint8_t b = (pixel & 0x1f) * 255 / 31;
        gray[x] = (uint8_t)((77 * r + 150 * g + 29 * b) >> 8);
    }
}

esp_err_t camera_capture_gray96(uint8_t *output, size_t output_size)
{
    if (output == NULL || output_size < 96 * 96) return ESP_ERR_INVALID_ARG;
    camera_fb_t *fb = esp_camera_fb_get();
    if (!fb) return ESP_FAIL;
    for (size_t y = 0; y < 96; ++y) frame_to_gray96_row(fb, y, output + y * 96);
    esp_camera_fb_return(fb);
    return ESP_OK;
}

static esp_err_t gray_handler(httpd_req_t *req)
{
    camera_fb_t *fb = esp_camera_fb_get();
    if (!fb) {
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "capture failed");
        return ESP_FAIL;
    }
    httpd_resp_set_type(req, "application/octet-stream");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_hdr(req, "X-Image-Width", "96");
    httpd_resp_set_hdr(req, "X-Image-Height", "96");
    httpd_resp_set_hdr(req, "X-Image-Format", "GRAY8");
    uint8_t gray[96];
    esp_err_t err = ESP_OK;
    for (size_t y = 0; y < 96 && err == ESP_OK; ++y) {
        frame_to_gray96_row(fb, y, gray);
        err = httpd_resp_send_chunk(req, (const char *)gray, sizeof(gray));
    }
    if (err == ESP_OK) err = httpd_resp_send_chunk(req, NULL, 0);
    esp_camera_fb_return(fb);
    return err;
}

static esp_err_t pgm_handler(httpd_req_t *req)
{
    static const char pgm_header[] = "P5\n96 96\n255\n";
    camera_fb_t *fb = esp_camera_fb_get();
    if (!fb) {
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "capture failed");
        return ESP_FAIL;
    }
    httpd_resp_set_type(req, "image/x-portable-graymap");
    httpd_resp_set_hdr(req, "Content-Disposition", "inline; filename=capture.pgm");
    uint8_t gray[96];
    esp_err_t err = httpd_resp_send_chunk(req, pgm_header, sizeof(pgm_header) - 1);
    for (size_t y = 0; y < 96 && err == ESP_OK; ++y) {
        frame_to_gray96_row(fb, y, gray);
        err = httpd_resp_send_chunk(req, (const char *)gray, sizeof(gray));
    }
    if (err == ESP_OK) err = httpd_resp_send_chunk(req, NULL, 0);
    esp_camera_fb_return(fb);
    return err;
}

static size_t stream_jpeg_chunk(void *arg, size_t index, const void *data, size_t len)
{
    httpd_req_t *req = (httpd_req_t *)arg;
    return httpd_resp_send_chunk(req, data, len) == ESP_OK ? len : 0;
}

static esp_err_t stream_handler(httpd_req_t *req)
{
    static const char boundary[] = "\r\n--frame\r\n";
    static const char header[] = "Content-Type: image/jpeg\r\n\r\n";
    esp_err_t err = httpd_resp_set_type(req, "multipart/x-mixed-replace;boundary=frame");
    if (err != ESP_OK) return err;

    while (true) {
        camera_fb_t *fb = esp_camera_fb_get();
        if (!fb) return ESP_FAIL;
        err = httpd_resp_send_chunk(req, boundary, sizeof(boundary) - 1);
        if (err == ESP_OK) err = httpd_resp_send_chunk(req, header, sizeof(header) - 1);
        if (err != ESP_OK) {
            esp_camera_fb_return(fb);
            break;
        }

        bool converted = frame2jpg_cb(fb, 70, stream_jpeg_chunk, req);
        esp_camera_fb_return(fb);
        if (!converted) {
            ESP_LOGW(TAG, "stream ended during JPEG conversion");
            err = ESP_FAIL;
            break;
        }
    }
    return err;
}

esp_err_t camera_server_start(void)
{
    httpd_config_t config = HTTPD_DEFAULT_CONFIG();
    config.max_uri_handlers = 8;
    config.stack_size = 8192;
    config.send_wait_timeout = 20;
    config.lru_purge_enable = true;
    ESP_RETURN_ON_ERROR(httpd_start(&s_httpd, &config), TAG, "HTTP server start failed");

    const httpd_uri_t routes[] = {
        {.uri = "/", .method = HTTP_GET, .handler = index_handler},
        {.uri = "/capture", .method = HTTP_GET, .handler = capture_handler},
        {.uri = "/capture.pgm", .method = HTTP_GET, .handler = pgm_handler},
        {.uri = "/gray", .method = HTTP_GET, .handler = gray_handler},
        {.uri = "/stream", .method = HTTP_GET, .handler = stream_handler},
    };
    for (size_t i = 0; i < sizeof(routes) / sizeof(routes[0]); ++i) {
        ESP_RETURN_ON_ERROR(httpd_register_uri_handler(s_httpd, &routes[i]), TAG,
                            "route registration failed");
    }
    ESP_LOGI(TAG, "camera web server started");
    return ESP_OK;
}
