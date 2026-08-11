#include "head_features.h"

#include <cmath>
#include <cstring>

#include "esp_heap_caps.h"
#include "esp_log.h"
#include "tensorflow/lite/micro/micro_interpreter.h"
#include "tensorflow/lite/micro/micro_mutable_op_resolver.h"
#include "tensorflow/lite/schema/schema_generated.h"

extern const uint8_t head_features_8d_int8_tflite_start[]
    asm("_binary_head_features_8d_int8_tflite_start");
extern const uint8_t head_features_8d_int8_tflite_end[]
    asm("_binary_head_features_8d_int8_tflite_end");

namespace {
constexpr size_t kTensorArenaBytes = 256 * 1024;
constexpr float kOutputScale = 0.026226934045553207f;
constexpr int kOutputZeroPoint = -128;
constexpr float kScaleTolerance = 1.0e-8f;
const char *kTag = "head_features";

tflite::MicroInterpreter *s_interpreter;
uint8_t *s_tensor_arena;

tflite::MicroMutableOpResolver<5> &resolver()
{
    static tflite::MicroMutableOpResolver<5> instance;
    static bool initialized = false;
    if (!initialized) {
        instance.AddQuantize();
        instance.AddConv2D();
        instance.AddMaxPool2D();
        instance.AddMean();
        instance.AddFullyConnected();
        initialized = true;
    }
    return instance;
}

bool has_shape(const TfLiteTensor *tensor, const int *shape, int rank)
{
    if (tensor == nullptr || tensor->dims == nullptr || tensor->dims->size != rank) {
        return false;
    }
    for (int i = 0; i < rank; ++i) {
        if (tensor->dims->data[i] != shape[i]) return false;
    }
    return true;
}
}  // namespace

esp_err_t head_features_init(void)
{
    const size_t model_size = static_cast<size_t>(
        head_features_8d_int8_tflite_end - head_features_8d_int8_tflite_start);
    if (model_size == 0) return ESP_ERR_INVALID_SIZE;

    const tflite::Model *model = tflite::GetModel(head_features_8d_int8_tflite_start);
    if (model->version() != TFLITE_SCHEMA_VERSION) {
        ESP_LOGE(kTag, "model schema %lu, runtime schema %d",
                 static_cast<unsigned long>(model->version()), TFLITE_SCHEMA_VERSION);
        return ESP_ERR_INVALID_VERSION;
    }

    s_tensor_arena = static_cast<uint8_t *>(heap_caps_malloc(
        kTensorArenaBytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    const char *arena_location = "PSRAM";
    if (s_tensor_arena == nullptr) {
        arena_location = "internal RAM";
        s_tensor_arena = static_cast<uint8_t *>(heap_caps_malloc(
            kTensorArenaBytes, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT));
    }
    if (s_tensor_arena == nullptr) return ESP_ERR_NO_MEM;

    static tflite::MicroInterpreter interpreter(model, resolver(), s_tensor_arena,
                                                 kTensorArenaBytes);
    s_interpreter = &interpreter;
    if (s_interpreter->AllocateTensors() != kTfLiteOk) {
        ESP_LOGE(kTag, "AllocateTensors failed (arena=%u bytes)",
                 static_cast<unsigned>(kTensorArenaBytes));
        s_interpreter = nullptr;
        heap_caps_free(s_tensor_arena);
        s_tensor_arena = nullptr;
        return ESP_ERR_NO_MEM;
    }

    const TfLiteTensor *input = s_interpreter->input(0);
    const TfLiteTensor *output = s_interpreter->output(0);
    const int input_shape[] = {1, 96, 96, 1};
    const int output_shape[] = {1, static_cast<int>(HEAD_FEATURE_COUNT)};
    const bool input_ok = input != nullptr && input->type == kTfLiteUInt8 &&
                          input->bytes == HEAD_FEATURE_IMAGE_BYTES &&
                          has_shape(input, input_shape, 4) &&
                          std::fabs(input->params.scale - 1.0f) < kScaleTolerance &&
                          input->params.zero_point == 0;
    const bool output_ok = output != nullptr && output->type == kTfLiteInt8 &&
                           output->bytes == HEAD_FEATURE_COUNT &&
                           has_shape(output, output_shape, 2) &&
                           std::fabs(output->params.scale - kOutputScale) < kScaleTolerance &&
                           output->params.zero_point == kOutputZeroPoint;
    if (!input_ok || !output_ok) {
        ESP_LOGE(kTag, "unexpected model tensor interface");
        s_interpreter = nullptr;
        heap_caps_free(s_tensor_arena);
        s_tensor_arena = nullptr;
        return ESP_ERR_INVALID_SIZE;
    }

    ESP_LOGI(kTag, "model=%u bytes, arena=%s %u/%u bytes",
             static_cast<unsigned>(model_size), arena_location,
             static_cast<unsigned>(s_interpreter->arena_used_bytes()),
             static_cast<unsigned>(kTensorArenaBytes));
    ESP_LOGI(kTag, "input=[1,96,96,1] uint8 scale=%.9g zero=%ld bytes=%u",
             static_cast<double>(input->params.scale),
             static_cast<long>(input->params.zero_point),
             static_cast<unsigned>(input->bytes));
    ESP_LOGI(kTag, "output=[1,8] int8 scale=%.9g zero=%ld bytes=%u",
             static_cast<double>(output->params.scale),
             static_cast<long>(output->params.zero_point),
             static_cast<unsigned>(output->bytes));
    return ESP_OK;
}

esp_err_t head_features_extract(const uint8_t *gray96, size_t image_size,
                                int8_t features[HEAD_FEATURE_COUNT])
{
    if (s_interpreter == nullptr || gray96 == nullptr || features == nullptr ||
        image_size != HEAD_FEATURE_IMAGE_BYTES) {
        return ESP_ERR_INVALID_ARG;
    }
    TfLiteTensor *input = s_interpreter->input(0);
    memcpy(input->data.uint8, gray96, HEAD_FEATURE_IMAGE_BYTES);
    if (s_interpreter->Invoke() != kTfLiteOk) return ESP_FAIL;
    const TfLiteTensor *output = s_interpreter->output(0);
    memcpy(features, output->data.int8, HEAD_FEATURE_COUNT);
    return ESP_OK;
}
