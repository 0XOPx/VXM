using System.Buffers.Binary;
namespace VXM;
public sealed record VxmHeader(ushort Major, ushort Minor, uint Flags, ulong FileSize, ulong DurationUs, uint TrackCount, uint VideoCount, uint AudioCount, uint SubtitleCount, ulong MetadataOffset, ulong TrackTableOffset, ulong SegmentIndexOffset);
public static class VxmHeaderCodec
{
    public const int HeaderSize = 76;
    public static uint Crc32(ReadOnlySpan<byte> data)
    {
        uint crc = 0xFFFFFFFF;
        foreach (byte value in data)
        {
            crc ^= value;
            for (int i = 0; i < 8; i++) crc = (crc >> 1) ^ (0xEDB88320u & (uint)-(int)(crc & 1));
        }
        return crc ^ 0xFFFFFFFF;
    }
    public static byte[] Encode(VxmHeader h)
    {
        byte[] b = new byte[HeaderSize];
        "VXM\0"u8.CopyTo(b);
        BinaryPrimitives.WriteUInt16LittleEndian(b.AsSpan(4), h.Major);
        BinaryPrimitives.WriteUInt16LittleEndian(b.AsSpan(6), h.Minor);
        BinaryPrimitives.WriteUInt32LittleEndian(b.AsSpan(8), HeaderSize);
        BinaryPrimitives.WriteUInt32LittleEndian(b.AsSpan(12), h.Flags);
        BinaryPrimitives.WriteUInt64LittleEndian(b.AsSpan(16), h.FileSize);
        BinaryPrimitives.WriteUInt64LittleEndian(b.AsSpan(24), h.DurationUs);
        BinaryPrimitives.WriteUInt32LittleEndian(b.AsSpan(32), h.TrackCount);
        BinaryPrimitives.WriteUInt32LittleEndian(b.AsSpan(36), h.VideoCount);
        BinaryPrimitives.WriteUInt32LittleEndian(b.AsSpan(40), h.AudioCount);
        BinaryPrimitives.WriteUInt32LittleEndian(b.AsSpan(44), h.SubtitleCount);
        BinaryPrimitives.WriteUInt64LittleEndian(b.AsSpan(48), h.MetadataOffset);
        BinaryPrimitives.WriteUInt64LittleEndian(b.AsSpan(56), h.TrackTableOffset);
        BinaryPrimitives.WriteUInt64LittleEndian(b.AsSpan(64), h.SegmentIndexOffset);
        BinaryPrimitives.WriteUInt32LittleEndian(b.AsSpan(72), Crc32(b));
        return b;
    }
    public static VxmHeader Decode(ReadOnlySpan<byte> source)
    {
        if (source.Length < HeaderSize || !source[..4].SequenceEqual("VXM\0"u8)) throw new InvalidDataException("Invalid VXM signature");
        byte[] b = source[..HeaderSize].ToArray();
        uint expected = BinaryPrimitives.ReadUInt32LittleEndian(b.AsSpan(72));
        BinaryPrimitives.WriteUInt32LittleEndian(b.AsSpan(72), 0);
        if (Crc32(b) != expected) throw new InvalidDataException("VXM header CRC mismatch");
        ushort major = BinaryPrimitives.ReadUInt16LittleEndian(source[4..]);
        ushort minor = BinaryPrimitives.ReadUInt16LittleEndian(source[6..]);
        uint size = BinaryPrimitives.ReadUInt32LittleEndian(source[8..]);
        if (major != 1 || size != HeaderSize) throw new InvalidDataException("Unsupported VXM version or header size");
        return new VxmHeader(major, minor, BinaryPrimitives.ReadUInt32LittleEndian(source[12..]), BinaryPrimitives.ReadUInt64LittleEndian(source[16..]), BinaryPrimitives.ReadUInt64LittleEndian(source[24..]), BinaryPrimitives.ReadUInt32LittleEndian(source[32..]), BinaryPrimitives.ReadUInt32LittleEndian(source[36..]), BinaryPrimitives.ReadUInt32LittleEndian(source[40..]), BinaryPrimitives.ReadUInt32LittleEndian(source[44..]), BinaryPrimitives.ReadUInt64LittleEndian(source[48..]), BinaryPrimitives.ReadUInt64LittleEndian(source[56..]), BinaryPrimitives.ReadUInt64LittleEndian(source[64..]));
    }
}
