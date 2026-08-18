idf_component_register(
    SRCS "app_main.cpp" "camera_server.c" "head_features.cpp" "head_classifier.cpp"
    INCLUDE_DIRS "."
    REQUIRES esp_wifi esp_event esp_netif nvs_flash esp_http_server esp32-camera
             esp_driver_usb_serial_jtag esp_timer esp-tflite-micro led_strip
    EMBED_FILES "head_features_8d_int8.tflite"
)
