using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using Rhino.Display;

namespace RhinoAlmondBridge
{
    internal static class DisplayModeMenu
    {
        // Rhino's built-in IDs survive translations and renamed display modes.
        private static readonly Dictionary<Guid, string> StandardUses = new Dictionary<Guid, string>
        {
            [DisplayModeDescription.WireframeId] = "와이어로 윤곽과 내부 곡선을 함께 보며 선의 연결을 점검한다.",
            [DisplayModeDescription.ShadedId] = "불투명한 면의 음영으로 입체 형상과 면의 전환을 살핀다.",
            [DisplayModeDescription.RenderedId] = "재질과 조명을 표시해 마감의 색과 빛의 관계를 검토한다.",
            [DisplayModeDescription.RenderedShadowsId] = "재질과 그림자를 표시해 조명에 따른 음영을 검토한다.",
            [DisplayModeDescription.GhostedId] = "반투명한 면을 통해 외피와 내부 부재의 위치를 함께 살핀다.",
            [DisplayModeDescription.XRayId] = "면 뒤의 곡선과 점까지 표시해 가려진 선의 위치를 점검한다.",
            [DisplayModeDescription.TechId] = "윤곽선·교차선·꺾임선을 강조해 부재가 만나는 경계를 읽는다.",
            [DisplayModeDescription.ArtisticId] = "부드러운 연필선으로 형태를 표현해 스케치 구도를 검토한다.",
            [DisplayModeDescription.PenId] = "흰 바탕의 검은 펜 선으로 형태를 표현해 선의 가독성을 살핀다.",
            [DisplayModeDescription.AmbientOcclusionId] = "흰 면과 부드러운 접촉 음영으로 매스의 굴곡과 깊이를 비교한다.",
            [DisplayModeDescription.RaytracedId] = "광선 추적 미리보기로 재질의 반사와 조명 효과를 검토한다.",
            [DisplayModeDescription.MonochromeId] = "회색조 면과 검은 윤곽·경계선으로 매스와 개구부를 읽는다."
        };

        private static string Describe(DisplayModeDescription mode)
        {
            // Built-in presets can be edited without changing their IDs.
            var defaults = StandardUses.TryGetValue(mode.Id, out var description)
                ? $"기본값 기준: {description} " : "";

            var attributes = mode.DisplayAttributes;
            if (attributes == null)
            {
                return defaults + "현재 표시 설정을 읽을 수 없어 대표 뷰에서 선과 면의 표현을 확인한다.";
            }
            var shading = attributes.ShadingEnabled;
            var edges = attributes.ShowSurfaceEdges;
            var curves = attributes.ShowCurves;
            string State(bool enabled) => enabled ? "켬" : "끔";
            var flags = $"면 음영 {State(shading)}, 면 경계선 {State(edges)}, 곡선 {State(curves)}.";
            if (defaults.Length > 0) { return defaults + "현재 설정: " + flags; }

            // A custom name can be misleading. Use only the observed flags.
            var use = (shading, edges, curves) switch
            {
                (true, true, _) => "음영으로 읽은 입체 형상과 모서리를 함께 비교한다.",
                (true, false, true) => "음영 면에 대한 곡선의 위치를 점검한다.",
                (true, false, false) => "음영으로 면의 방향과 덩어리의 굴곡을 살핀다.",
                (false, true, true) => "곡선과 면 경계가 만나는 위치를 점검한다.",
                (false, true, false) => "면 경계의 연결과 꺾임을 점검한다.",
                (false, false, true) => "곡선의 연결과 끊김을 점검한다.",
                _ => "대표 뷰에서 점이나 메시 와이어 등 다른 표시 효과를 확인한다."
            };
            return $"{flags} {use}";
        }

        private static DisplayModeDescription[] GetModes() =>
            DisplayModeDescription.GetDisplayModes().Where(mode => mode.InMenu).ToArray();

        internal static JArray List(JArray warnings)
        {
            var modes = GetModes();
            if (modes.Length > 128)
                warnings.Add("display_modes: first 128 modes from the View Display Mode Menu returned.");
            return new JArray(modes.Take(128).Select(mode => new JObject
                { ["name"] = mode.EnglishName, ["id"] = mode.Id.ToString(), ["description"] = Describe(mode) }));
        }

        internal static DisplayModeDescription Resolve(string value)
        {
            var modes = GetModes();
            if (Guid.TryParse(value, out var id))
                return modes.FirstOrDefault(mode => mode.Id == id);
            var matches = modes.Where(mode =>
                String.Equals(mode.EnglishName, value, StringComparison.OrdinalIgnoreCase) ||
                String.Equals(mode.LocalName, value, StringComparison.OrdinalIgnoreCase)).ToArray();
            return matches.Length == 1 ? matches[0] : null;
        }

        internal static void VerifyApplied(RhinoViewport viewport, DisplayModeDescription mode)
        {
            if (viewport.DisplayMode?.Id != mode.Id)
                throw new InvalidOperationException("The viewport did not apply the requested display mode.");
        }
    }
}
