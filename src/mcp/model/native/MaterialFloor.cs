using System;
using Rhino.DocObjects;

namespace RhinoAlmondBridge
{
    internal static class MaterialFloor
    {
        private const string Key = "Floor";

        // Blank fills a missing key; an existing entry keeps its value and type.
        internal static bool Write(ObjectAttributes attributes, string floor)
        {
            if (floor == null)
            {
                throw new ArgumentNullException(nameof(floor));
            }
            var current = ObjectObservation.ExistingDictionary(attributes);
            if (current != null && current.ContainsKey(Key) &&
                (floor.Length == 0 || (current.TryGetString(Key, out var value) && value == floor)))
            {
                return false;
            }
            if (!attributes.UserDictionary.Set(Key, floor) || !Matches(attributes, floor))
            {
                throw new InvalidOperationException("Rhino did not retain the Floor value.");
            }
            return true;
        }

        internal static bool Matches(ObjectAttributes attributes, string floor)
        {
            var dictionary = ObjectObservation.ExistingDictionary(attributes);
            return dictionary != null && dictionary.TryGetString(Key, out var value) && value == floor;
        }
    }
}
