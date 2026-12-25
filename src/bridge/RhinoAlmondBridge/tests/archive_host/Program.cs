using System;
using System.IO;
using System.Text;
using RhinoAlmondBridge;
using System.Threading.Tasks;
using Newtonsoft.Json.Linq;

Console.OutputEncoding = new UTF8Encoding(false);
if (args.Length != 3 || args[0] != "--serve")
{
    Console.Error.WriteLine("Usage: ArchiveHost --serve <bundle-dir> <snapshot.json>");
    return 2;
}

var snapshot = JObject.Parse(File.ReadAllText(args[2]));
using var server = new ArchiveHttpServer(args[1], () => Task.FromResult(snapshot));
server.Start();
Console.WriteLine(server.Url);
Console.ReadLine(); // The test controls the lifetime through its stdin pipe.
return 0;
