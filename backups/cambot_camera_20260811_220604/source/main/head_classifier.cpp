#include "head_classifier.h"

#include <cstring>
#include <new>
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "tensorflow/lite/micro/micro_interpreter.h"
#include "tensorflow/lite/micro/micro_mutable_op_resolver.h"
#include "tensorflow/lite/schema/schema_generated.h"

extern const uint8_t head_classifier_int8_tflite_start[]
    asm("_binary_head_classifier_int8_tflite_start");
extern const uint8_t head_classifier_int8_tflite_end[]
    asm("_binary_head_classifier_int8_tflite_end");

namespace {
constexpr size_t kImageBytes = 96 * 96;
constexpr size_t kTensorArenaBytes = 256 * 1024;
constexpr float kHeadThreshold = 0.5f;
const char *kTag = "head_classifier";

tflite::MicroInterpreter *s_interpreter;
uint8_t *s_tensor_arena;

tflite::MicroMutableOpResolver<7> &resolver()
{
    static tflite::MicroMutableOpResolver<7> instance;
    static bool initialized = false;
    if (!initialized) {
        instance.AddQuantize();
        instance.AddConv2D();
        instance.AddMaxPool2D();
        instance.AddMean();
        instance.AddFullyConnected();
        instance.AddSoftmax();
        initialized = true;
    }
    return instance;
}
}  // namespace

esp_err_t head_classifier_init(void)
{
    const tflite::Model *model = tflite::GetModel(head_classifier_int8_tflite_start);
    if (model->version() != TFLITE_SCHEMA_VERSION) {
        ESP_LOGE(kTag, "model schema %lu, runtime schema %d",
                 static_cast<unsigned long>(model->version()), TFLITE_SCHEMA_VERSION);
        return ESP_ERR_INVALID_VERSION;
    }

    s_tensor_arena = static_cast<uint8_t *>(heap_caps_malloc(
        kTensorArenaBytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    if (s_tensor_arena == nullptr) {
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
        return ESP_ERR_NO_MEM;
    }

    const TfLiteTensor *input = s_interpreter->input(0);
    const TfLiteTensor *output = s_interpreter->output(0);
    if (input->type != kTfLiteUInt8 || input->bytes != kImageBytes ||
        output->type != kTfLiteUInt8 || output->bytes != 2) {
        ESP_LOGE(kTag, "unexpected model input/output tensors");
        return ESP_ERR_INVALID_SIZE;
    }
    ESP_LOGI(kTag, "INT8 model ready: %u bytes, arena used: %u bytes",
             static_cast<unsigned>(head_classifier_int8_tflite_end -
                                   head_classifier_int8_tflite_start),
             static_cast<unsigned>(s_interpreter->arena_used_bytes()));
    return ESP_OK;
}

esp_err_t head_classifier_predict(const uint8_t *gray96, size_t size,
                                  float *head_probability, bool *has_head)
{
    if (s_interpreter == nullptr || gray96 == nullptr || size != kImageBytes ||
        head_probability == nullptr || has_head == nullptr) {
        return ESP_ERR_INVALID_ARG;
    }
    TfLiteTensor *input = s_interpreter->input(0);
    // The converted model uses uint8 input scale=1 and zero point=0, so camera bytes copy directly.
    memcpy(input->data.uint8, gray96, kImageBytes);
    if (s_interpreter->Invoke() != kTfLiteOk) return ESP_FAIL;

    const TfLiteTensor *output = s_interpreter->output(0);
    const int head_value = output->data.uint8[1];
    *head_probability = (head_value - output->params.zero_point) * output->params.scale;
    *has_head = *head_probability >= kHeadThreshold;
    return ESP_OK;
}
