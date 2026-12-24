// RetroTV ARGB1555 scene compositor. Input records use the little-endian
// byte offset and byte count from make_scene_assets.py, followed by pixels.
#include <stdint.h>
#include <string.h>

int retrotv_overlay(uint16_t *frame, uint32_t frame_bytes,
                    const unsigned char *runs, uint32_t size,
                    const uint8_t *alpha, uint32_t start, uint32_t count)
{
    if (start > frame_bytes / 2 || count > frame_bytes / 2 - start) return -1;
    for (uint32_t i = 0; i < count; ++i) {
        uint32_t a = alpha[i];
        if (!a) continue;
        uint32_t c = frame[start + i];
        uint32_t r = ((c >> 10 & 31) * a + 128) >> 8;
        uint32_t g = ((c >> 5 & 31) * a + 128) >> 8;
        uint32_t b = ((c & 31) * a + 128) >> 8;
        frame[start + i] = c - ((r << 10) | (g << 5) | b);
    }

    uint32_t previous = 0;
    while (size) {
        uint32_t offset, bytes;
        if (size < 8) return -1;
        memcpy(&offset, runs, 4);
        memcpy(&bytes, runs + 4, 4);
        if ((offset | bytes) & 1 || !bytes || offset < previous ||
            offset > frame_bytes || bytes > frame_bytes - offset || bytes > size - 8)
            return -1;
        memcpy((unsigned char *)frame + offset, runs + 8, bytes);
        previous = offset + bytes;
        size -= bytes + 8;
        runs += bytes + 8;
    }
    return 0;
}
