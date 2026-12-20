using NightreignModLauncher.Infrastructure;
using NightreignModLauncher.Infrastructure.Services;
using System.Text.Json;

// The original service owns conversion, license checks and compatibility.
static JsonElement View(object value) => JsonSerializer.SerializeToElement(value);
static void Send(object value) => Console.WriteLine(JsonSerializer.Serialize(value));
try {
    if (args.Length < 2) return 2;
    var skins = new SkinService(new DataPaths(Path.GetFullPath(args[1])));
    if (args is ["list", _]) {
        var notes = new List<string>();
        var sources = skins.LaunchSources(notes).Select(p => Directory.GetParent(p)!.Name).ToArray();
        var snapshot = View(skins.List());
        var packs = snapshot.GetProperty("packs").EnumerateArray().Select(p => new {
            id=p.GetProperty("packageId"), name=p.GetProperty("displayName"),
            enabled=p.GetProperty("enabled"), locked=p.GetProperty("locked"),
            status=p.GetProperty("status"), outfits=p.GetProperty("outfits")
        }).ToArray();
        var users = View(skins.UserList()).GetProperty("skins");
        Send(new {sources, packs, users, skipped=notes.Count});
        return 0;
    }
    if (args is ["toggle", _, var id, var state]) {
        skins.SetEnabled(id, bool.Parse(state));
    } else if (args is ["install", _, var path]) {
        var info = View(skins.Inspect(path));
        if (info.GetProperty("pack").GetProperty("status").GetString() != "ok") return 3;
        await skins.InstallAsync(path);
    } else if (args is ["license", _, var key]) {
        var result=View(skins.ImportLicense(key));
        if (result.GetProperty("license").GetProperty("state").GetString()!="ok") return 4;
    } else if (args is ["custom", _, var source, var game] && OperatingSystem.IsWindows()) {
        var info=View(skins.UserInspect(source,game));
        var sets=info.GetProperty("sets").EnumerateArray().ToArray();
        if (sets.Length==0) return 5;
        if (sets.Length>info.GetProperty("free").GetInt32()) return 6;
        foreach(var set in sets) {
            var status=set.GetProperty("status").GetString();
            if (status=="sponsor") return 7;
            if (status!="ok") return 8;
        }
        var title=info.GetProperty("title").GetString() ?? "自制";
        skins.UserImport(source,sets.Select(s => (s.GetProperty("key").GetString()!,
            sets.Length==1 ? title : title+" "+s.GetProperty("file").GetString())).ToArray(),game);
        Send(new {added=sets.Length});
        return 0;
    } else return 2;
    Send(new {ok=true});
    return 0;
} catch (Exception e) {
    Console.Error.WriteLine(e.GetType().Name);
    return 1;
}
