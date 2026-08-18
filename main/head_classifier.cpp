#include "head_classifier.h"

#include <cmath>

#include "head_features.h"
#include "esp_log.h"

namespace {
constexpr float kFeatureScale = 0.026226934045553207f;
constexpr int kFeatureZeroPoint = -128;
constexpr float kHeadThreshold = 0.5f;
const char *kTag = "head_classifier";

// Rows are the eight digital features; columns are [headless, head]. These are
// the frozen bias-free CIM-layer weights, evaluated digitally on the ESP32.
constexpr float kWeights[HEAD_FEATURE_COUNT][2] = {
    {-0.16272592544555664f, -0.3665035665035248f},
    { 0.9455403685569763f,   0.36154091358184814f},
    { 0.4916837215423584f,  -0.23884069919586182f},
    {-0.336378276348114f,    0.8265992403030396f},
    { 0.37774795293807983f, -0.4867849051952362f},
    {-0.2134329229593277f,   1.0203548669815063f},
    { 0.9381403923034668f,  -0.048951324075460434f},
    { 0.7713012099266052f,  -0.3542526960372925f},
};
}  // namespace

esp_err_t head_classifier_init(void)
{
    const esp_err_t result = head_features_init();
    if (result == ESP_OK) {
        ESP_LOGI(kTag, "digital 8x2 classifier ready (bias-free, threshold=%.2f)",
                 static_cast<double>(kHeadThreshold));
    }
    return result;
}

esp_err_t head_classifier_predict(const uint8_t *gray96, size_t size,
                                  float *head_probability, bool *has_head)
{
    if (gray96 == nullptr || head_probability == nullptr || has_head == nullptr) {
        return ESP_ERR_INVALID_ARG;
    }

    int8_t quantized_features[HEAD_FEATURE_COUNT];
    const esp_err_t result =
        head_features_extract(gray96, size, quantized_features);
    if (result != ESP_OK) return result;

    float logits[2] = {0.0f, 0.0f};
    for (size_t feature = 0; feature < HEAD_FEATURE_COUNT; ++feature) {
        const float real_feature =
            (static_cast<int>(quantized_features[feature]) - kFeatureZeroPoint) *
            kFeatureScale;
        logits[0] += real_feature * kWeights[feature][0];
        logits[1] += real_feature * kWeights[feature][1];
    }

    // Two-class Softmax reduced to a numerically stable logistic expression.
    *head_probability = 1.0f / (1.0f + std::exp(logits[0] - logits[1]));
    *has_head = *head_probability >= kHeadThreshold;
    return ESP_OK;
}
