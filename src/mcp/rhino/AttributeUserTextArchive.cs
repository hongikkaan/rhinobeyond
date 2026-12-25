using System;
using System.Buffers.Binary;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.Json;
using Rhino.DocObjects;
using Rhino.FileIO;
using Rhino.Runtime;

namespace RhinoAlmondBridge
{
    // Rhino 8 ON_UserStringList archive, via public CommonObject.ToJSON/FromBase64String.
    // Format: https://github.com/mcneel/opennurbs/blob/8.x/opennurbs_userdata.cpp
    // Envelope and CRC: https://github.com/mcneel/opennurbs/blob/8.x/opennurbs_archive.cpp
    internal static class AttributeUserTextArchive
    {
        private const int RhinoVersion = 8;
        private const int ArchiveVersion = 80;
        private const int HeaderSize = sizeof(uint) + sizeof(long);
        private const int ChecksumSize = sizeof(uint);
        private const uint OpenNurbsClass = 0x00027ffa;
        private const uint ClassUserData = 0x00027ffd;
        private const uint UserDataHeader = 0x0002fff9;
        private const uint ClassEnd = 0x80027fff;
        private const uint AnonymousChunk = 0x40008000;
        private const uint ShortChunk = 0x80000000;
        private const byte UserDataVersion = 0x22;
        private const int ListMajorVersion = 1;
        private const int ListMinorVersion = 0;
        private const int ArchiveGuidSize = 16;
        private const int ListVersionSize = 2 * sizeof(int);
        private const int ListHeaderSize = ListVersionSize + sizeof(int);
        private static readonly Guid UserStringList = new Guid("CE28DE29-F4C5-4FAA-A50A-C3A6849B6329");
        private static readonly Encoding Unicode = new UnicodeEncoding(false, false, true);

        internal static Dictionary<string, string> Read(ObjectAttributes attributes, int count)
        {
            var archive = Encode(attributes);
            var location = FindList(archive.Bytes);
            var text = DecodeList(archive.Bytes, location.List);
            Require(text.Count == count);
            return text;
        }

        internal static ObjectAttributes Create(IDictionary<string, string> text)
        {
            // Let Rhino produce the class and user-data envelope from a fresh attributes object.
            // It is never attached to a document, and the entire seed list is replaced below.
            using var seed = new ObjectAttributes();
            string key = text.Keys.First();
            Require(seed.SetUserString(key, key));
            var archive = Encode(seed);
            var location = FindList(archive.Bytes);
            var seedText = DecodeList(archive.Bytes, location.List);
            Require(seedText.Count == 1 && seedText.TryGetValue(key, out var seedValue) && seedValue == key);

            byte[] list = EncodeList(text);
            byte[] bytes = archive.Bytes;
            int delta = list.Length - (location.List.End - location.List.Start);
            var updated = new byte[checked(bytes.Length + delta)];
            bytes.AsSpan(0, location.List.Start).CopyTo(updated);
            list.CopyTo(updated.AsSpan(location.List.Start));
            bytes.AsSpan(location.List.End).CopyTo(updated.AsSpan(location.List.End + delta));
            UpdateSize(updated, location.Root, delta);
            UpdateSize(updated, location.Data, delta);
            UpdateSize(updated, location.Envelope, delta);

            // Only the seed donor is deserialized. Other attribute user data never round-trips.
            var donor = CommonObject.FromBase64String(ArchiveVersion, archive.OpenNurbs, Convert.ToBase64String(updated));
            if (donor is ObjectAttributes attributes && attributes.UserStringCount == text.Count)
            {
                return attributes;
            }
            donor?.Dispose();
            throw new InvalidOperationException("Rhino could not read the prepared User Text list.");
        }

        private static (byte[] Bytes, int OpenNurbs) Encode(ObjectAttributes attributes)
        {
            using var json = JsonDocument.Parse(attributes.ToJSON(new SerializationOptions
                { RhinoVersion = RhinoVersion, WriteUserData = true }));
            var root = json.RootElement;
            Require(root.GetProperty("archive3dm").GetInt32() == ArchiveVersion);
            return (root.GetProperty("data").GetBytesFromBase64(), root.GetProperty("opennurbs").GetInt32());
        }

        private readonly record struct Chunk(uint Type, int Start, int Body, int End);
        private readonly record struct Location(Chunk Root, Chunk Data, Chunk Envelope, Chunk List);

        private static Location FindList(ReadOnlySpan<byte> bytes)
        {
            var root = ReadChunk(bytes, 0, bytes.Length);
            Require(root.Type == OpenNurbsClass && root.End == bytes.Length);
            Location? found = null;
            for (int next = root.Body; next < root.End;)
            {
                var chunk = ReadChunk(bytes, next, root.End);
                next = chunk.End;
                if (chunk.Type == ClassEnd)
                {
                    Require(next == root.End && found.HasValue);
                    return found.Value;
                }
                if (chunk.Type != ClassUserData)
                {
                    continue;
                }

                Require(chunk.Body < chunk.End && bytes[chunk.Body] == UserDataVersion);
                var header = ReadChunk(bytes, chunk.Body + 1, chunk.End);
                Require(header.Type == UserDataHeader && header.End - header.Body >= 2 * ArchiveGuidSize + ChecksumSize);
                if (new Guid(bytes.Slice(header.Body, ArchiveGuidSize)) != UserStringList)
                {
                    continue;
                }
                Require(!found.HasValue && new Guid(bytes.Slice(header.Body + ArchiveGuidSize, ArchiveGuidSize)) == UserStringList);
                CheckCrc(bytes, header, header.End - header.Body - ChecksumSize);
                var envelope = ReadChunk(bytes, header.End, chunk.End);
                Require(envelope.Type == AnonymousChunk && envelope.End == chunk.End);
                var list = ReadChunk(bytes, envelope.Body, envelope.End - ChecksumSize);
                Require(list.Type == AnonymousChunk && list.End == envelope.End - ChecksumSize);
                // openNURBS excludes nested chunks from their parent checksum.
                CheckCrc(bytes, envelope, 0);
                found = new Location(root, chunk, envelope, list);
            }
            throw BadArchive();
        }

        private static Dictionary<string, string> DecodeList(ReadOnlySpan<byte> bytes, Chunk list)
        {
            var text = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            int end = list.End - ChecksumSize;
            Require(end - list.Body >= ListHeaderSize);
            CheckCrc(bytes, list, ListHeaderSize);
            int next = list.Body;
            ReadVersion(bytes, ref next, end);
            int count = ReadInt(bytes, ref next, end);
            Require(count >= 0 && count <= (end - next) / (HeaderSize + ListHeaderSize));
            for (int i = 0; i < count; i++)
            {
                var entry = ReadChunk(bytes, next, end);
                Require(entry.Type == AnonymousChunk);
                int bodyEnd = entry.End - ChecksumSize;
                CheckCrc(bytes, entry, bodyEnd - entry.Body);
                int offset = entry.Body;
                ReadVersion(bytes, ref offset, bodyEnd);
                string key = ReadString(bytes, ref offset, bodyEnd);
                string value = ReadString(bytes, ref offset, bodyEnd);
                Require(offset == bodyEnd && key.Length != 0 && text.TryAdd(key, value));
                next = entry.End;
            }
            Require(next == end);
            return text;
        }

        private static void ReadVersion(ReadOnlySpan<byte> data, ref int offset, int end)
        {
            int major = ReadInt(data, ref offset, end);
            int minor = ReadInt(data, ref offset, end);
            Require(major == ListMajorVersion && minor == ListMinorVersion);
        }

        private static byte[] EncodeList(IDictionary<string, string> text)
        {
            using var stream = new MemoryStream();
            using var writer = new BinaryWriter(stream);
            WriteHeader(writer);
            WriteVersion(writer);
            writer.Write(text.Count);
            foreach (var pair in text)
            {
                int start = (int)stream.Position;
                WriteHeader(writer);
                WriteVersion(writer);
                WriteString(writer, pair.Key);
                WriteString(writer, pair.Value);
                int entrySize = (int)stream.Position - start - HeaderSize;
                FinishChunk(writer, start, entrySize);
            }
            FinishChunk(writer, 0, ListHeaderSize);
            return stream.ToArray();
        }

        private static void WriteVersion(BinaryWriter writer)
        {
            writer.Write(ListMajorVersion);
            writer.Write(ListMinorVersion);
        }

        private static void WriteString(BinaryWriter writer, string text)
        {
            writer.Write(text.Length == 0 ? 0 : checked(text.Length + 1));
            if (text.Length != 0)
            {
                writer.Write(Unicode.GetBytes(text));
                writer.Write((ushort)0);
            }
        }

        private static string ReadString(ReadOnlySpan<byte> bytes, ref int offset, int end)
        {
            int length = ReadInt(bytes, ref offset, end);
            Require(length >= 0 && length <= (end - offset) / sizeof(ushort));
            if (length == 0)
            {
                return "";
            }

            int size = length * sizeof(ushort);
            Require(BinaryPrimitives.ReadUInt16LittleEndian(bytes.Slice(offset + size - sizeof(ushort))) == 0);
            string value = Unicode.GetString(bytes.Slice(offset, size - sizeof(ushort)));
            offset += size;
            return value;
        }

        private static int ReadInt(ReadOnlySpan<byte> bytes, ref int offset, int end)
        {
            Require(end - offset >= sizeof(int));
            int value = BinaryPrimitives.ReadInt32LittleEndian(bytes.Slice(offset));
            offset += sizeof(int);
            return value;
        }

        private static Chunk ReadChunk(ReadOnlySpan<byte> bytes, int start, int end)
        {
            Require(start >= 0 && end <= bytes.Length && end - start >= HeaderSize);
            uint type = BinaryPrimitives.ReadUInt32LittleEndian(bytes.Slice(start));
            long size = (type & ShortChunk) != 0 ? 0 : BinaryPrimitives.ReadInt64LittleEndian(bytes.Slice(start + sizeof(uint)));
            int body = start + HeaderSize;
            Require(size >= 0 && size <= end - body);
            return new Chunk(type, start, body, body + (int)size);
        }

        private static void CheckCrc(ReadOnlySpan<byte> bytes, Chunk chunk, int crcSize)
        {
            int payloadSize = chunk.End - chunk.Body - ChecksumSize;
            Require(crcSize >= 0 && crcSize <= payloadSize);
            uint expected = BinaryPrimitives.ReadUInt32LittleEndian(bytes.Slice(chunk.End - ChecksumSize));
            Require(expected == Crc32(bytes.Slice(chunk.Body, crcSize)));
        }

        private static void WriteHeader(BinaryWriter writer)
        {
            writer.Write(AnonymousChunk);
            writer.Write(0L);
        }

        private static void FinishChunk(BinaryWriter writer, int start, int crcSize)
        {
            var stream = (MemoryStream)writer.BaseStream;
            int body = start + HeaderSize;
            writer.Write(Crc32(stream.GetBuffer().AsSpan(body, crcSize)));
            int end = (int)stream.Position;
            stream.Position = start + sizeof(uint);
            writer.Write((long)(end - body));
            stream.Position = end;
        }

        private static void UpdateSize(Span<byte> bytes, Chunk chunk, int delta) =>
            BinaryPrimitives.WriteInt64LittleEndian(bytes.Slice(chunk.Start + sizeof(uint)), chunk.End - chunk.Body + (long)delta);

        private static uint Crc32(ReadOnlySpan<byte> bytes)
        {
            const uint polynomial = 0xedb88320;
            uint state = uint.MaxValue;
            foreach (byte value in bytes)
            {
                state ^= value;
                for (int bit = 0; bit < 8; bit++)
                {
                    state = (state & 1) == 0 ? state >> 1 : (state >> 1) ^ polynomial;
                }
            }
            return state ^ uint.MaxValue;
        }

        private static void Require(bool valid)
        {
            if (!valid)
            {
                throw BadArchive();
            }
        }

        private static InvalidOperationException BadArchive() =>
            new InvalidOperationException("Unrecognized Rhino 8 User Text archive.");
    }
}
