using System;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using Rhino.Collections;
using Rhino.DocObjects;
using Rhino.Geometry;

namespace RhinoAlmondBridge
{
    public static partial class ObjectObservation
    {
        private const int MaxDictionaryDepth = 32;
        private static readonly Encoding StrictUtf8 = new UTF8Encoding(false, true);

        // Hash source fields rather than the truncated comparison shown to the user.
        internal static string IntersectionMetadataDigest(RhinoObject obj)
        {
            try
            {
                using var hash = SHA256.Create();
                using var sink = new CryptoStream(Stream.Null, hash, CryptoStreamMode.Write);
                using var writer = new BinaryWriter(sink, StrictUtf8, leaveOpen: true);
                var attributes = obj.Attributes;
                WriteValue(writer, attributes.Name, 0);
                writer.Write(attributes.LayerIndex);
                writer.Write(attributes.MaterialIndex);
                writer.Write((int)attributes.MaterialSource);
                writer.Write((int)attributes.ColorSource);
                writer.Write(attributes.ObjectColor.ToArgb());
                writer.Write((int)attributes.Mode);

                var text = AttributeUserText.Read(attributes);
                writer.Write(text.Count);
                foreach (var pair in text.OrderBy(pair => pair.Key, StringComparer.Ordinal))
                {
                    writer.Write(pair.Key);
                    writer.Write(pair.Value);
                }

                WriteValue(writer, ExistingDictionary(attributes), 0);
                WriteValue(writer, ExistingDictionary(obj.Geometry), 0);
                writer.Flush();
                sink.FlushFinalBlock();
                return Convert.ToHexString(hash.Hash);
            }
            catch (Exception)
            {
                // A partial value must never authorize removal, even when it looks unchanged.
                return null;
            }
        }

        private static void WriteValue(BinaryWriter writer, object value, int depth)
        {
            writer.Write(value != null);
            if (value == null)
            {
                return;
            }

            Type type = value.GetType();
            writer.Write(type.FullName);
            switch (value)
            {
                case ArchivableDictionary dictionary:
                    WriteDictionary(writer, dictionary, depth);
                    return;
                case byte[] bytes:
                    writer.Write(bytes.Length);
                    writer.Write(bytes);
                    return;
                case Array array when type.IsSZArray && IsScalar(type.GetElementType()):
                    writer.Write(array.Length);
                    foreach (var item in array)
                    {
                        WriteValue(writer, item, depth);
                    }
                    return;
                case Point3d point:
                    writer.Write(point.X);
                    writer.Write(point.Y);
                    writer.Write(point.Z);
                    return;
            }
            WriteScalar(writer, value);
        }

        private static void WriteDictionary(BinaryWriter writer, ArchivableDictionary dictionary, int depth)
        {
            if (depth >= MaxDictionaryDepth)
            {
                throw new InvalidDataException("Dictionary nesting exceeds the verification limit.");
            }
            // Length and type delimiters distinguish absent, empty and differently typed values.
            WriteValue(writer, dictionary.Name, depth);
            writer.Write(dictionary.Version);
            var keys = dictionary.Keys;
            if (keys.Length != dictionary.Count)
            {
                throw new InvalidDataException("Dictionary keys could not be verified.");
            }
            writer.Write(keys.Length);
            foreach (var key in keys.OrderBy(key => key, StringComparer.Ordinal))
            {
                if (!dictionary.TryGetValue(key, out var value))
                {
                    throw new InvalidDataException("Dictionary value could not be read.");
                }
                writer.Write(key);
                WriteValue(writer, value, depth + 1);
            }
        }

        private static bool IsScalar(Type type) => (type.IsPrimitive && type != typeof(IntPtr) && type != typeof(UIntPtr)) ||
            type == typeof(string) || type == typeof(Guid);

        private static void WriteScalar(BinaryWriter writer, object value)
        {
            switch (value)
            {
                case string text: writer.Write(text); break;
                case bool flag: writer.Write(flag); break;
                case byte number: writer.Write(number); break;
                case sbyte number: writer.Write(number); break;
                case char character: writer.Write((ushort)character); break;
                case short number: writer.Write(number); break;
                case ushort number: writer.Write(number); break;
                case int number: writer.Write(number); break;
                case uint number: writer.Write(number); break;
                case long number: writer.Write(number); break;
                case ulong number: writer.Write(number); break;
                case float number: writer.Write(number); break;
                case double number: writer.Write(number); break;
                case Guid identity: writer.Write(identity.ToByteArray()); break;
                default: throw new InvalidDataException("Unsupported dictionary value in duplicate metadata.");
            }
        }
    }
}
