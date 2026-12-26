using System;
using RhinoBeyond.Engine;
using Rhino;

namespace RhinoBeyondBridge;

internal static class DocumentDispatch
{
    // A document change must escape the payload error serializer.
    internal static string Run(BridgeDispatchContext context, string json, Func<RhinoDoc, string, string> dispatch)
    {
        context.ValidateDocument();
        string response = dispatch(context.Document, json);
        context.ValidateDocument();
        return response;
    }
}
