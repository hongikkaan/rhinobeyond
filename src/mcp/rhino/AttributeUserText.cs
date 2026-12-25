using System;
using System.Collections.Generic;
using System.Linq;
using Rhino.DocObjects;
using Rhino.DocObjects.Custom;

namespace RhinoAlmondBridge
{
    internal static class AttributeUserText
    {
        // RhinoCommon may omit empty values. Read the standard archive list only when needed.
        internal static Dictionary<string, string> Read(ObjectAttributes attributes)
        {
            var text = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            int count = attributes.UserStringCount;
            if (count == 0)
            {
                return text;
            }

            var strings = attributes.GetUserStrings();
            if (strings?.Count == count && strings.AllKeys.All(key => strings[key] != null))
            {
                foreach (string key in strings.AllKeys)
                {
                    text.Add(key, strings[key]);
                }
                return text;
            }

            using var copy = attributes.Duplicate();
            return AttributeUserTextArchive.Read(copy, count);
        }

        // The caller owns a detached attributes copy. The document never sees partial edits.
        internal static bool Write(ObjectAttributes attributes, IDictionary<string, string> writes)
        {
            var text = Read(attributes);
            var changes = writes.Where(pair => !text.TryGetValue(pair.Key, out var value) || value != pair.Value).ToArray();
            if (changes.Length == 0)
            {
                return false;
            }

            if (changes.Any(pair => pair.Value.Length == 0))
            {
                foreach (var pair in changes)
                {
                    text[pair.Key] = pair.Value;
                }
                using var donor = AttributeUserTextArchive.Create(text);
                ReplaceText(attributes, donor);
                if (!Matches(Read(attributes), text))
                {
                    throw new InvalidOperationException("Rhino did not retain the complete User Text list.");
                }
                return true;
            }

            foreach (var pair in changes)
            {
                if (!attributes.SetUserString(pair.Key, pair.Value))
                {
                    throw new InvalidOperationException("Rhino refused User Text: " + pair.Key);
                }
            }
            return true;
        }

        internal static bool Remove(ObjectAttributes attributes, IEnumerable<string> keys, ICollection<string> removedKeys = null)
        {
            var text = Read(attributes);
            bool changed = false;
            foreach (var key in keys)
            {
                var match = text.Keys.FirstOrDefault(k => String.Equals(k, key, StringComparison.OrdinalIgnoreCase));
                if (match == null)
                {
                    continue;
                }
                if (!attributes.DeleteUserString(match))
                {
                    throw new InvalidOperationException("Rhino refused deleting User Text: " + match);
                }
                text.Remove(match);
                removedKeys?.Add(key);
                changed = true;
            }
            if (changed && !Matches(Read(attributes), text))
            {
                throw new InvalidOperationException("Rhino did not retain User Text deletion.");
            }
            return changed;
        }

        internal static bool Matches(IDictionary<string, string> actual, IDictionary<string, string> expected) =>
            actual.Count == expected.Count &&
            expected.All(pair => actual.TryGetValue(pair.Key, out var value) && value == pair.Value);

        private static void ReplaceText(ObjectAttributes attributes, ObjectAttributes donor)
        {
            Guid text = UserData.MoveUserDataFrom(donor);
            if (text == Guid.Empty)
            {
                throw new InvalidOperationException("Cannot transfer Rhino's User Text list.");
            }

            Guid saved = UserData.MoveUserDataFrom(attributes);
            try
            {
                UserData.MoveUserDataTo(attributes, text, true);
            }
            finally
            {
                // The destination list wins the one collision. All other user data moves back unchanged.
                if (saved != Guid.Empty)
                {
                    UserData.MoveUserDataTo(attributes, saved, true);
                }
            }
        }
    }
}
