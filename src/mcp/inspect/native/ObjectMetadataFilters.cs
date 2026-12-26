using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using Rhino.Collections;
using Rhino.DocObjects;

namespace RhinoBeyondBridge
{
    public static partial class ObjectObservation
    {
        const int MaxMetadataConditions = 16;
        const int MaxDictionaryValues = 4096;
        const int MaxSideTerms = 64;
        internal const int TextValueStateVersion = 10;
        const string ValueState = "value_state";
        const string Missing = "missing", Blank = "blank", Populated = "populated";
        static readonly string[] FilterSides = { "include", "exclude" };

        enum MetadataSource { Text, Dictionary }
        enum MetadataShape { Values, KeysOrValues }
        enum MetadataTerm { Key, Value }

        // Explicit modes apply to each side independently. Multiple terms require an explicit mode.
        static void ValidateSideMode(JToken mode, int count, string path)
        {
            if (mode == null)
            {
                if (count > 1)
                {
                    throw new ArgumentException($"Multiple {path} values require {path}_mode=any or all.");
                }
                return;
            }
            if (mode.Type != JTokenType.String || ((string)mode != "all" && (string)mode != "any"))
            {
                throw new ArgumentException($"{path}_mode must be any or all.");
            }
        }

        // Group references and metadata conditions use the same bounded sides.
        static IEnumerable<(string Side, JArray Terms, JToken Mode)> ReadFilterSides(
            JObject sides, string path, string description)
        {
            foreach (string side in FilterSides)
            {
                var mode = sides[side + "_mode"];
                if (sides[side] == null && mode == null)
                {
                    continue;
                }
                if (!(sides[side] is JArray terms) || terms.Count < 1 || terms.Count > MaxSideTerms)
                {
                    throw new ArgumentException($"{path}.{side} requires 1..{MaxSideTerms} {description}.");
                }
                yield return (side, terms, mode);
            }
        }

        static void ValidateMetadataFilter(JToken token, string key, MetadataSource source, MetadataShape shape)
        {
            if (token == null)
            {
                return;
            }
            if (!(token is JObject sides))
            {
                ValidateMetadataValues(token, key, source, shape);
                return;
            }

            string path = "filters." + key;
            if (sides.Count == 0 || sides.Properties().Any(p =>
                !FilterSides.Contains(p.Name) &&
                (shape == MetadataShape.Values || !FilterSides.Any(side => p.Name == side + "_mode"))))
            {
                throw new ArgumentException($"{path} requires include or exclude and permits only the corresponding side modes.");
            }

            foreach (var (side, list, mode) in ReadFilterSides(sides, path, "conditions"))
            {
                ValidateSideMode(mode, list.Count, path + "." + side);
                if (list.Count == 1 && list[0] is JObject value && (value["any_of"] != null || value[ValueState] != null))
                {
                    ValidateMetadataValues(list, key, source, shape);
                }
                else if (shape != MetadataShape.KeysOrValues || list.Any(term => !ValidMetadataTerm(term, source, MetadataTerm.Key)))
                {
                    throw new ArgumentException($"{path}.{side} requires key-only conditions or one value comparison.");
                }
            }
        }

        static void ValidateMetadataValues(JToken token, string key, MetadataSource source, MetadataShape shape = MetadataShape.Values)
        {
            if (!(token is JArray conditions) || conditions.Count > MaxMetadataConditions)
            {
                throw new ArgumentException($"filters.{key} must be an array of up to {MaxMetadataConditions} conditions.");
            }

            if (conditions.Any(term => !ValidMetadataTerm(term, source, MetadataTerm.Value) &&
                !(source == MetadataSource.Text && shape == MetadataShape.KeysOrValues && ValidTextState(term))))
            {
                string format = source == MetadataSource.Text ? "key and string" : "source=attributes|geometry, key and scalar";
                throw new ArgumentException($"Each {key} condition requires {format} any_of values (1..{MaxSideTerms}).");
            }
        }

        static bool ValidTextState(JToken token) => token is JObject { Count: 2 } term &&
            term["key"]?.Type == JTokenType.String && !String.IsNullOrEmpty((string)term["key"]) &&
            term[ValueState]?.Type == JTokenType.String && ((string)term[ValueState] is Missing or Blank or Populated);

        static bool ValidMetadataTerm(JToken token, MetadataSource source, MetadataTerm kind)
        {
            if (!(token is JObject term) || term["key"]?.Type != JTokenType.String ||
                String.IsNullOrEmpty((string)term["key"]))
            {
                return false;
            }
            if (source == MetadataSource.Dictionary && (term["source"]?.Type != JTokenType.String ||
                ((string)term["source"] != "attributes" && (string)term["source"] != "geometry")))
            {
                return false;
            }
            // Required fields and an exact member count reject unknown properties.
            int keyFields = source == MetadataSource.Text ? 1 : 2;
            if (kind == MetadataTerm.Key)
            {
                return term.Count == keyFields;
            }
            return term.Count == keyFields + 1 &&
                (term["any_of"] is JArray values && values.Count >= 1 && values.Count <= MaxSideTerms &&
                 values.All(value => source == MetadataSource.Text ? value.Type == JTokenType.String : Scalar(value)));
        }

        internal static void ValidateUserText(JToken token)
        {
            if (token != null)
            {
                ValidateMetadataValues(token, "user_text", MetadataSource.Text);
            }
        }

        internal static void ValidateUserDictionary(JToken token) =>
            ValidateMetadataFilter(token, "user_dictionary", MetadataSource.Dictionary, MetadataShape.Values);

        internal static bool MatchesObjectMetadata(RhinoObject obj, JToken userText, JToken userDictionary)
        {
            if (userText != null && !(userText is JArray { Count: 0 }))
            {
                var text = AttributeUserText.Read(obj.Attributes);
                if (!MatchesMetadata(userText, term => MatchesText(text, term)))
                {
                    return false;
                }
            }

            if (userDictionary == null || userDictionary is JArray { Count: 0 })
            {
                return true;
            }
            // Each storage location is read at most once, and only if a term uses it.
            var attributes = new Lazy<ArchivableDictionary>(() => ExistingDictionary(obj.Attributes));
            var geometry = new Lazy<ArchivableDictionary>(() => ExistingDictionary(obj.Geometry));
            return MatchesMetadata(userDictionary, term => MatchesDictionary(
                (string)term["source"] == "attributes" ? attributes.Value : geometry.Value, term));
        }

        static bool MatchesText(IReadOnlyDictionary<string, string> text, JToken term)
        {
            bool exists = text.TryGetValue((string)term["key"], out var actual);
            return (string)term[ValueState] switch
            {
                Missing => !exists,
                Blank => exists && String.IsNullOrWhiteSpace(actual),
                Populated => exists && !String.IsNullOrWhiteSpace(actual),
                _ => exists && (!(term["any_of"] is JArray expected) || expected.Values<string>().Contains(actual, StringComparer.Ordinal))
            };
        }

        static bool Scalar(JToken token) => token.Type == JTokenType.String || token.Type == JTokenType.Boolean ||
            token.Type == JTokenType.Integer || token.Type == JTokenType.Float;

        static bool MatchesSide<T>(IEnumerable<T> terms, string mode, Func<T, bool> matches) =>
            mode == "any" ? terms.Any(matches) : terms.All(matches);

        static bool MatchesMetadata(JToken filter, Func<JToken, bool> matches)
        {
            if (filter is JArray legacy)
            {
                return legacy.All(matches);
            }
            var sides = (JObject)filter;
            return (!(sides["include"] is JArray include) || MatchesSide(include, (string)sides["include_mode"], matches)) &&
                   (!(sides["exclude"] is JArray exclude) || !MatchesSide(exclude, (string)sides["exclude_mode"], matches));
        }

        static bool MatchesDictionary(ArchivableDictionary dictionary, JToken term)
        {
            string key = (string)term["key"];
            if (dictionary == null || !dictionary.ContainsKey(key))
            {
                return false;
            }
            if (!(term["any_of"] is JArray expected))
            {
                return true;
            }

            var raw = dictionary[key];
            object[] values;
            if (!(raw is string) && raw is IEnumerable sequence && !(raw is ArchivableDictionary))
            {
                values = sequence.Cast<object>().Take(MaxDictionaryValues + 1).ToArray();
                if (values.Length > MaxDictionaryValues)
                {
                    throw new ArgumentException($"Dictionary filter value exceeds {MaxDictionaryValues} items; narrow the object set.");
                }
            }
            else
            {
                values = new[] { raw };
            }
            return values.Select(ScalarValue).Any(value => value != null && expected.Any(option => JToken.DeepEquals(value, option)));
        }

        static JToken ScalarValue(object value)
        {
            if (value is string || value is bool || value is byte || value is short || value is int || value is long ||
                value is sbyte || value is ushort || value is uint || value is ulong || value is float || value is double || value is decimal)
            {
                return JToken.FromObject(value);
            }
            return null;
        }
    }
}
