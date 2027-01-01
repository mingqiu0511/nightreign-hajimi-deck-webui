using NightreignModLauncher.Infrastructure;
using NightreignModLauncher.Infrastructure.Services;
using System.Reflection;
using System.Text.Json;

// The original service owns conversion, license checks and compatibility.
static JsonElement View(object value) => JsonSerializer.SerializeToElement(value);
static void Send(object value) => Console.WriteLine(JsonSerializer.Serialize(value));
static object Call(object target, string name, params object[] args) {
    var m = target.GetType().GetMethod(name, BindingFlags.Public | BindingFlags.Instance)
            ?? throw new MissingMethodException(target.GetType().Name, name);
    var ps = m.GetParameters();
    var call = new object[ps.Length];
    for (int i = 0; i < ps.Length; i++) call[i] = i < args.Length ? args[i] : ps[i].DefaultValue;
    try { return m.Invoke(target, call)!; }
    catch (TargetInvocationException ex) { throw ex.InnerException ?? ex; }
}
static async Task CallAsync(object target, string name, params object[] args) {
    if (Call(target, name, args) is Task t) await t;
}
try {
    if (args.Length < 2) return 2;
    var skins = new SkinService(new DataPaths(Path.GetFullPath(args[1])));
    if (args is ["list", _]) {
        var notes = new List<string>();
        var sources = ((IEnumerable<string>)Call(skins, "LaunchSources", notes)).Select(p => Directory.GetParent(p)!.Name).ToArray();
        var snapshot = View(Call(skins, "List"));
        var packs = snapshot.GetProperty("packs").EnumerateArray().Select(p => new {
            id=p.GetProperty("packageId"), name=p.GetProperty("displayName"),
            enabled=p.GetProperty("enabled"), locked=p.GetProperty("locked"),
            status=p.GetProperty("status"), outfits=p.GetProperty("outfits")
        }).ToArray();
        var users = View(Call(skins, "UserList")).GetProperty("skins");
        Send(new {sources, packs, users, skipped=notes.Count});
        return 0;
    }
    if (args is ["toggle", _, var id, var state]) {
        Call(skins, "SetEnabled", id, bool.Parse(state));
    } else if (args is ["install", _, var path]) {
        var info = View(Call(skins, "Inspect", path));
        if (info.GetProperty("pack").GetProperty("status").GetString() != "ok") return 3;
        await CallAsync(skins, "InstallAsync", path);
    } else if (args is ["license", _, var key]) {
        var result=View(Call(skins, "ImportLicense", key));
        if (result.GetProperty("license").GetProperty("state").GetString()!="ok") return 4;
    } else if (args is ["custom", _, var source, var game] && OperatingSystem.IsWindows()) {
        var info=View(Call(skins, "UserInspect", source, game));
        var sets=info.GetProperty("sets").EnumerateArray().ToArray();
        if (sets.Length==0) return 5;
        if (sets.Length>info.GetProperty("free").GetInt32()) return 6;
        foreach(var set in sets) {
            var status=set.GetProperty("status").GetString();
            if (status=="sponsor") return 7;
            if (status!="ok") return 8;
        }
        var title=info.GetProperty("title").GetString() ?? "自制";
        Call(skins, "UserImport", source, sets.Select(s => (s.GetProperty("key").GetString()!,
            sets.Length==1 ? title : title+" "+s.GetProperty("file").GetString())).ToArray(), game);
        Send(new {added=sets.Length});
        return 0;
    } else return 2;
    Send(new {ok=true});
    return 0;
} catch (Exception e) {
    Console.Error.WriteLine(e.GetType().Name);
    return 1;
}
