#if defined(__linux__) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif

#include <oqs/common.h>

#include "nebula_crypto_system_random.h"
#include <stdlib.h>
#include <string.h>
#if defined(_WIN32)
#include <malloc.h>
#endif

void *OQS_MEM_aligned_alloc(size_t alignment, size_t size) {
  if (alignment < sizeof(void *)) alignment = sizeof(void *);
#if defined(_WIN32)
  if ((alignment & (alignment - 1)) != 0) return NULL;
  return _aligned_malloc(size, alignment);
#else
  void *ptr = NULL;
  if (posix_memalign(&ptr, alignment, size) != 0) return NULL;
  return ptr;
#endif
}

void OQS_MEM_aligned_free(void *ptr) {
#if defined(_WIN32)
  _aligned_free(ptr);
#else
  free(ptr);
#endif
}

// liboqs common.c uses a volatile function pointer for its portable
// cleanse implementation to keep this write observable before free.
void OQS_MEM_aligned_secure_free(void *ptr, size_t length) {
  if (ptr == NULL) return;
  static void *(*volatile cleanse)(void *, int, size_t) = memset;
  cleanse(ptr, 0, length);
  OQS_MEM_aligned_free(ptr);
}

void OQS_randombytes(uint8_t *random_array, size_t bytes_to_read) {
  if (nebula_crypto_system_random(random_array, bytes_to_read) != 0) abort();
}
