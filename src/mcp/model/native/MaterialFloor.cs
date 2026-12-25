using System;
using System.Collections.Generic;
using System.Linq;
using Rhino.DocObjects;

namespace RhinoAlmondBridge
{
    internal static class MaterialFloor
    {
        private const string Key = "Floor";

        // Blank fills a missing key; an existing entry keeps its value and type.
        internal static bool Write(ObjectAttributes attributes, object floor)
        {
            ArgumentNullException.ThrowIfNull(floor);
            var current = ObjectObservation.ExistingDictionary(attributes);
            if (current != null && current.ContainsKey(Key) &&
                (floor is string { Length: 0 } || Matches(attributes, floor)))
            {
                return false;
            }

            bool written = floor switch
            {
                string name => attributes.UserDictionary.Set(Key, name),
                string[] names => attributes.UserDictionary.Set(Key, names),
                _ => throw new ArgumentException("Floor must be a string or string array.", nameof(floor))
            };
            if (!written || !Matches(attributes, floor))
            {
                throw new InvalidOperationException("Rhino did not retain the Floor value.");
            }
            return true;
        }

        internal static bool Matches(ObjectAttributes attributes, object floor)
        {
            var dictionary = ObjectObservation.ExistingDictionary(attributes);
            if (dictionary == null || !dictionary.TryGetValue(Key, out var stored))
            {
                return false;
            }

            return floor switch
            {
                string name => stored is string actual && actual == name,
                IEnumerable<string> names => stored is IEnumerable<string> actual && names.SequenceEqual(actual),
                _ => true // For a preserved legacy value, confirm the key still exists.
            };
        }
    }
}
