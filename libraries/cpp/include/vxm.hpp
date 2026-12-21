#ifndef VXM_HPP
#define VXM_HPP
#include <array>
#include <cstddef>
#include <cstdint>
#include <span>
#include <stdexcept>
namespace vxm {
inline constexpr std::size_t header_size = 76;
struct Header {
    std::uint16_t major = 1;
    std::uint16_t minor = 0;
    std::uint32_t flags = 0;
    std::uint64_t file_size = 0;
    std::uint64_t duration_us = 0;
    std::uint32_t track_count = 0;
    std::uint32_t video_count = 0;
    std::uint32_t audio_count = 0;
    std::uint32_t subtitle_count = 0;
    std::uint64_t metadata_offset = 0;
    std::uint64_t track_table_offset = 0;
    std::uint64_t segment_index_offset = 0;
};
std::uint32_t crc32(std::span<const std::byte> data);
std::array<std::byte, header_size> encode_header(const Header& header);
Header decode_header(std::span<const std::byte> data);
}
#endif
