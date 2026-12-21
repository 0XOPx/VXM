#include "vxm.hpp"
#include <algorithm>
namespace vxm {
static void put16(std::byte* p, std::uint16_t v) { p[0]=std::byte(v); p[1]=std::byte(v>>8); }
static void put32(std::byte* p, std::uint32_t v) { for(int i=0;i<4;i++) p[i]=std::byte(v>>(i*8)); }
static void put64(std::byte* p, std::uint64_t v) { for(int i=0;i<8;i++) p[i]=std::byte(v>>(i*8)); }
static std::uint16_t get16(const std::byte* p) { return std::uint16_t(std::to_integer<unsigned>(p[0]) | (std::to_integer<unsigned>(p[1])<<8)); }
static std::uint32_t get32(const std::byte* p) { std::uint32_t v=0; for(int i=0;i<4;i++) v|=std::uint32_t(std::to_integer<unsigned>(p[i]))<<(i*8); return v; }
static std::uint64_t get64(const std::byte* p) { std::uint64_t v=0; for(int i=0;i<8;i++) v|=std::uint64_t(std::to_integer<unsigned>(p[i]))<<(i*8); return v; }
std::uint32_t crc32(std::span<const std::byte> data) {
    std::uint32_t c=0xFFFFFFFFu;
    for(auto b:data) { c^=std::to_integer<std::uint8_t>(b); for(int i=0;i<8;i++) c=(c>>1)^(0xEDB88320u & std::uint32_t(-int(c&1u))); }
    return c^0xFFFFFFFFu;
}
std::array<std::byte,header_size> encode_header(const Header& h) {
    std::array<std::byte,header_size> b{};
    b[0]=std::byte{'V'}; b[1]=std::byte{'X'}; b[2]=std::byte{'M'}; b[3]=std::byte{0};
    put16(b.data()+4,h.major); put16(b.data()+6,h.minor); put32(b.data()+8,header_size); put32(b.data()+12,h.flags);
    put64(b.data()+16,h.file_size); put64(b.data()+24,h.duration_us); put32(b.data()+32,h.track_count);
    put32(b.data()+36,h.video_count); put32(b.data()+40,h.audio_count); put32(b.data()+44,h.subtitle_count);
    put64(b.data()+48,h.metadata_offset); put64(b.data()+56,h.track_table_offset); put64(b.data()+64,h.segment_index_offset);
    put32(b.data()+72,crc32(b));
    return b;
}
Header decode_header(std::span<const std::byte> data) {
    if(data.size()<header_size || data[0]!=std::byte{'V'} || data[1]!=std::byte{'X'} || data[2]!=std::byte{'M'} || data[3]!=std::byte{0}) throw std::runtime_error("Invalid VXM header");
    std::array<std::byte,header_size> b{};
    std::copy_n(data.begin(),header_size,b.begin());
    auto expected=get32(b.data()+72);
    put32(b.data()+72,0);
    if(crc32(b)!=expected) throw std::runtime_error("VXM header CRC mismatch");
    Header h;
    h.major=get16(data.data()+4); h.minor=get16(data.data()+6);
    if(h.major!=1 || get32(data.data()+8)!=header_size) throw std::runtime_error("Unsupported VXM version or header size");
    h.flags=get32(data.data()+12); h.file_size=get64(data.data()+16); h.duration_us=get64(data.data()+24);
    h.track_count=get32(data.data()+32); h.video_count=get32(data.data()+36); h.audio_count=get32(data.data()+40); h.subtitle_count=get32(data.data()+44);
    h.metadata_offset=get64(data.data()+48); h.track_table_offset=get64(data.data()+56); h.segment_index_offset=get64(data.data()+64);
    return h;
}
}
