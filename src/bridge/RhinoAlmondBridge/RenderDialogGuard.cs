using System;
using Rhino;
using Rhino.Render;

namespace RhinoAlmondBridge
{
    /// <summary>
    /// Suppresses interactive RDK missing-image/support-file dialogs before linked or worksession loads.
    /// </summary>
    internal static class RenderDialogGuard
    {
        private static readonly Guid RdkPlugInId = new Guid("16592D58-4A2F-401D-BF5E-3B87741C1B1B");

        internal static void SuppressMissingSupportPrompts()
        {
            try
            {
                if (SupportOptions.CheckSupportFilesBeforeRendering())
                {
                    SupportOptions.SetCheckSupportFilesBeforeRendering(false);
                }
            }
            catch
            {
                // Offline unit fixtures or headless environments without live RDK must not fail.
            }

            try
            {
                var settings = PersistentSettings.FromPlugInId(RdkPlugInId);
                if (settings != null &&
                    settings.TryGetChild("RendererSupport", out var rendererSupport) &&
                    rendererSupport != null &&
                    rendererSupport.TryGetBool("CheckSupportFilesBeforeRendering", out bool check) &&
                    check)
                {
                    rendererSupport.SetBool("CheckSupportFilesBeforeRendering", false);
                }
            }
            catch
            {
                // Ignore when RDK plugin settings are unavailable.
            }
        }
    }
}
