namespace RhinoBeyond.Engine;

// One generation. All transitions and receipt snapshots share BoundBridge's lock.
internal sealed class NativeRequestState
{
    internal sealed class Request
    {
        internal string Phase { get; private set; } = "receiving";
        internal string Completion { get; private set; } = "rejected";

        internal void Queue() => Phase = "queued";
        internal void Enter() => Phase = "running";
        internal void FinishUi(bool returned)
        {
            Completion = returned ? "completed" : Phase == "running" ? "failed" : "rejected";
            Phase = "sending";
        }
    }

    readonly HashSet<string> accepted = new(StringComparer.Ordinal);
    readonly HashSet<Request> active = new();
    string completedStatus = "none";
    internal string OperationId { get; private set; } = "";
    internal int Pending => active.Count;
    internal string Completion => Pending != 0 ? "running" : completedStatus;
    internal string Phase => active.Any(r => r.Phase == "running") ? "running" :
        active.Any(r => r.Phase == "queued") ? "queued" :
        active.Any(r => r.Phase == "receiving") ? "receiving" :
        Pending != 0 ? "sending" : "listening";

    internal Request Accept(string operation, string id)
    {
        if (Pending != 0 && OperationId != operation)
            throw new IOException("A previous native operation has not drained.");
        if (!accepted.Add(id))
            throw new IOException("This native request ID has already been accepted.");
        if (OperationId != operation)
        {
            OperationId = operation;
            completedStatus = "none";
        }
        var request = new Request();
        active.Add(request);
        return request;
    }

    internal void BeginUi(Request request)
    {
        if (request.Phase != "queued" || active.Any(r => r.Phase == "running"))
            throw new IOException("Another native request is still executing in this session.");
        request.Enter();
    }

    internal void FinishSend(Request request)
    {
        active.Remove(request);
        completedStatus = Worst(completedStatus, request.Completion);
    }

    static string Worst(string first, string second)
    {
        static int Rank(string value) => value switch { "failed" => 3, "rejected" => 2, "completed" => 1, _ => 0 };
        return Rank(first) >= Rank(second) ? first : second;
    }
}
