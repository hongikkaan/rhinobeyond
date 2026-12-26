namespace RhinoBeyond.Engine;

/// <summary>Read-only checks before creating storage or selecting a default library.</summary>
public static class StorageTransition
{
    private const string PreviousFolder = ".almond";

    internal static bool Reserved(string part) =>
        part.Equals(PreviousFolder, StringComparison.OrdinalIgnoreCase) ||
        part.Equals(".rhinobeyond", StringComparison.OrdinalIgnoreCase);

    private static bool Present(string path, bool directory = true)
    {
        FileAttributes attributes;
        try { attributes = File.GetAttributes(path); }
        catch (FileNotFoundException) { return false; }
        catch (DirectoryNotFoundException) { return false; }
        if (attributes.HasFlag(FileAttributes.ReparsePoint) || attributes.HasFlag(FileAttributes.Directory) != directory)
            throw new IOException("Invalid data location or link: " + path);
        return true;
    }

    internal static void CheckProject(SessionPaths paths)
    {
        var previous = Path.Combine(Path.GetDirectoryName(paths.ModelPath)!, PreviousFolder);
        if (Present(previous))
            throw new IOException("Previous project storage exists. Resolve the data transition before connecting: " + previous);
        if (!Present(paths.Storage)) return;
        if (Present(paths.StateDb, directory: false))
        {
            if (new FileInfo(paths.StateDb).Length == 0)
                throw new IOException("Empty project database requires offline recovery: " + paths.StateDb);
            return;
        }
        if (new[] { "-wal", "-shm", "-journal" }.Any(suffix => Present(paths.StateDb + suffix, directory: false)) ||
            (Present(Path.Combine(paths.Storage, "produced")) && !Present(Path.Combine(paths.Storage, "DB"), directory: false)))
            throw new IOException("Project data without a database requires offline recovery.");
    }

    public static string Library(string local, string name, string? selected, string variable)
    {
        if (!String.IsNullOrEmpty(selected)) return selected;
        var current = Path.Combine(local, "RhinoBeyond", name);
        var previousRoot = Path.Combine(local, "Almond");
        var previous = Path.Combine(previousRoot, name);
        // Match user_storage.check_default. Explicit paths keep linked sources at their physical location.
        if (Present(previousRoot) && Present(previous))
            throw new IOException("Existing library at " + previous + ". Select its verified location with " + variable + ".");
        if (Present(Path.Combine(local, "RhinoBeyond"))) Present(current);
        return current;
    }
}
