using System;
using System.IO;
using System.Security.Cryptography;

namespace RhinoAlmondBridge
{
    internal static class AssetFileHash
    {
        internal static string Compute(string path)
        {
            using var stream = File.OpenRead(path);
            return Convert.ToHexString(SHA256.HashData(stream));
        }
    }
}
