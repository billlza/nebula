#ifndef NEBULA_CRYPTO_SYSTEM_RANDOM_H
#define NEBULA_CRYPTO_SYSTEM_RANDOM_H

#include <stddef.h>

#if defined(_WIN32)
#include <limits.h>
#include <windows.h>
#include <bcrypt.h>
#elif defined(__APPLE__)
#include <stdlib.h>
#elif defined(__linux__)
#include <errno.h>
#include <sys/random.h>
#else
#error "nebula-crypto requires a supported system random source"
#endif

/* Return zero only after the OS has filled the entire buffer. The C++ bridge
 * reports failures, while liboqs has a void callback and must stop on error. */
static inline int nebula_crypto_system_random(unsigned char *buffer, size_t length) {
  if (length == 0) return 0;
#if defined(_WIN32)
  while (length != 0) {
    const ULONG chunk = length > ULONG_MAX ? ULONG_MAX : (ULONG)length;
    const NTSTATUS status = BCryptGenRandom(NULL, buffer, chunk, BCRYPT_USE_SYSTEM_PREFERRED_RNG);
    if (status != 0) return (int)status;
    buffer += chunk;
    length -= chunk;
  }
#elif defined(__APPLE__)
  arc4random_buf(buffer, length);
#else
  while (length != 0) {
    const ssize_t count = getrandom(buffer, length, 0);
    if (count < 0 && errno == EINTR) continue;
    if (count < 0) return errno;
    if (count == 0) return EIO;
    buffer += count;
    length -= (size_t)count;
  }
#endif
  return 0;
}

#endif
