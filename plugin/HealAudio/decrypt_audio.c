#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stddef.h>
#include "third_party/twofish.h"

static INIT_ONCE initialized = INIT_ONCE_STATIC_INIT;

static BOOL CALLBACK initialize(PINIT_ONCE once, void *parameter, void **context) {
    (void)once;
    (void)parameter;
    (void)context;
    Twofish_initialise();
    return TRUE;
}

__declspec(dllexport) int dglab_decrypt_audio(Twofish_Byte *input, Twofish_Byte *output, size_t size,
                                             Twofish_Byte *key, int key_size, Twofish_Byte *iv) {
    if (!size || size % 16 || key_size < 16 || key_size > 32) return 0;
    if (!InitOnceExecuteOnce(&initialized, initialize, NULL, NULL)) return 0;

    Twofish_key schedule;
    Twofish_prepare_key(key, key_size, &schedule);
    Twofish_Byte *previous = iv;
    for (size_t offset = 0; offset < size; offset += 16) {
        Twofish_decrypt(&schedule, input + offset, output + offset);
        for (size_t index = 0; index < 16; ++index) output[offset + index] ^= previous[index];
        previous = input + offset;
    }
    SecureZeroMemory(&schedule, sizeof schedule);
    return 1;
}
