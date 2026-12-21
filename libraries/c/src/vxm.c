#include "vxm.h"
#include <string.h>

static uint16_t rd16(const uint8_t *p) { return (uint16_t)p[0] | ((uint16_t)p[1] << 8); }
static uint32_t rd32(const uint8_t *p) { return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24); }
static uint64_t rd64(const uint8_t *p) { return (uint64_t)rd32(p) | ((uint64_t)rd32(p + 4) << 32); }
static void wr16(uint8_t *p, uint16_t v) { p[0]=(uint8_t)v; p[1]=(uint8_t)(v>>8); }
static void wr32(uint8_t *p, uint32_t v) { p[0]=(uint8_t)v; p[1]=(uint8_t)(v>>8); p[2]=(uint8_t)(v>>16); p[3]=(uint8_t)(v>>24); }
static void wr64(uint8_t *p, uint64_t v) { wr32(p,(uint32_t)v); wr32(p+4,(uint32_t)(v>>32)); }

uint32_t vxm_crc32(const void *data, size_t size) {
    const uint8_t *p = (const uint8_t *)data;
    uint32_t crc = 0xFFFFFFFFu;
    size_t i;
    for (i = 0; i < size; ++i) {
        unsigned j;
        crc ^= p[i];
        for (j = 0; j < 8; ++j) crc = (crc >> 1) ^ (0xEDB88320u & (uint32_t)-(int32_t)(crc & 1u));
    }
    return crc ^ 0xFFFFFFFFu;
}

int vxm_read_header(const uint8_t *data, size_t size, vxm_header *h) {
    uint8_t copy[VXM_HEADER_SIZE];
    uint32_t expected;
    if (!data || !h || size < VXM_HEADER_SIZE || memcmp(data, "VXM\0", 4) != 0) return 0;
    memcpy(copy, data, VXM_HEADER_SIZE);
    expected = rd32(copy + 72);
    memset(copy + 72, 0, 4);
    if (vxm_crc32(copy, VXM_HEADER_SIZE) != expected) return 0;
    h->major=rd16(data+4); h->minor=rd16(data+6); h->flags=rd32(data+12);
    h->file_size=rd64(data+16); h->duration_us=rd64(data+24); h->track_count=rd32(data+32);
    h->video_count=rd32(data+36); h->audio_count=rd32(data+40); h->subtitle_count=rd32(data+44);
    h->metadata_offset=rd64(data+48); h->track_table_offset=rd64(data+56); h->segment_index_offset=rd64(data+64);
    return h->major == VXM_VERSION_MAJOR && rd32(data+8) == VXM_HEADER_SIZE;
}

int vxm_write_header(uint8_t *data, size_t size, const vxm_header *h) {
    if (!data || !h || size < VXM_HEADER_SIZE) return 0;
    memset(data, 0, VXM_HEADER_SIZE);
    memcpy(data, "VXM\0", 4);
    wr16(data+4,h->major); wr16(data+6,h->minor); wr32(data+8,VXM_HEADER_SIZE); wr32(data+12,h->flags);
    wr64(data+16,h->file_size); wr64(data+24,h->duration_us); wr32(data+32,h->track_count);
    wr32(data+36,h->video_count); wr32(data+40,h->audio_count); wr32(data+44,h->subtitle_count);
    wr64(data+48,h->metadata_offset); wr64(data+56,h->track_table_offset); wr64(data+64,h->segment_index_offset);
    wr32(data+72,0); wr32(data+72,vxm_crc32(data,VXM_HEADER_SIZE));
    return 1;
}
