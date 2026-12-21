#ifndef VXM_H
#define VXM_H
#include <stddef.h>
#include <stdint.h>
#define VXM_HEADER_SIZE 76u
#define VXM_VERSION_MAJOR 1u
#define VXM_VERSION_MINOR 0u
typedef struct {
    uint16_t major;
    uint16_t minor;
    uint32_t flags;
    uint64_t file_size;
    uint64_t duration_us;
    uint32_t track_count;
    uint32_t video_count;
    uint32_t audio_count;
    uint32_t subtitle_count;
    uint64_t metadata_offset;
    uint64_t track_table_offset;
    uint64_t segment_index_offset;
} vxm_header;
uint32_t vxm_crc32(const void *data, size_t size);
int vxm_read_header(const uint8_t *data, size_t size, vxm_header *header);
int vxm_write_header(uint8_t *data, size_t size, const vxm_header *header);
#endif
