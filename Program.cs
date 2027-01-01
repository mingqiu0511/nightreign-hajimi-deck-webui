using NightreignModLauncher.Infrastructure;
using NightreignModLauncher.Infrastructure.Services;
using NightreignModLauncher.Core.Models;
using System.Text.Json;
using System.IO.Compression;

if (!OperatingSystem.IsLinux() || args.Length != 1) return 2;
var mode = args[0];
bool test = mode is "test" or "cloud-test";
bool cloud = mode is "cloud-status" or "cloud-upload" or "cloud-restore" or "cloud-test";
var home = Environment.GetEnvironmentVariable("HAJIMI_SESSION");
if (home == null || !home.StartsWith("/run/user/") || !Directory.Exists(home)) return 3;
var paths = new DataPaths(Path.Combine(home,"Data"));
var records = new BattleRecordsService(paths);
var vault = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory,"..","account.enc"));
var dir = Path.Combine(home,"Data","Lobby");
string pass = null;
bool unlocked = false;
try {
    if (!test && (cloud || mode is "login" or "sync" or "history" or "profile" or "refresh")) {
        pass=Console.ReadLine();
        if (pass==null || pass.Length<8) return 10;
        if (File.Exists(vault)) Vault.Load(dir,vault,pass);
        else if (mode!="login") return 8;
        unlocked=true;
    }
    if (mode is "list" or "history") {
        foreach (var run in await records.SummariesAsync())
            Console.WriteLine(run.ToJsonString());
        return 0;
    }
    var ids = new LobbyIdentity(paths);
    var fake = new Fake();
    var lan = new OneClickLanService(paths);
    var party = new LanPartyService(paths, lan, () => false);
    var lobbyClient = mode=="refresh" ? new LobbyClient(() => ids.Token,baseUri:null,handler:new ReadOnlyAccount())
        : mode=="profile" ? new LobbyClient(() => ids.Token,new Uri("https://offline.invalid/"),new Offline())
        : test ? new LobbyClient(() => ids.Token,new Uri("https://mock.invalid/"), fake) : null;
    using var lobby = CreateLobbyService(paths, lan, new SpecialSteamService(paths,lan), party, lobbyClient, ids);
    Func<SkinService> skins = () => new SkinService(paths);
    var redeem = new SkinRedeemService(new UpdateFeedService(paths,new QuickUpdateService(paths)),skins,f => f());
    using var account = new AccountService(paths,lobby,redeem,skins);
    using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(mode=="refresh"?15:90));
    var ct = timeout.Token;
    // Each command has a fresh RAM home. Restore the original LAN name and card from the account snapshot.
    if (mode is ("sync" or "profile" or "refresh") && ids.Account?.Last is { } snapshot &&
        snapshot["nickname"]?.GetValue<string>() is { Length: > 0 } nickname && !string.IsNullOrWhiteSpace(nickname))
        await lobby.TakeAccountProfileAsync(snapshot,nickname,ct);
    if (mode is "profile" or "refresh") {
        if(ids.Account==null) return 8;
        var state=await account.StatusAsync(ct);
        FriendsSnapshot friends=null;
        if(state.Online && state.SignedIn && mode=="refresh") {
            try { friends=await account.FriendsAsync(ct); }
            catch (Exception ex) when(ex is HttpRequestException or OperationCanceledException or InvalidOperationException or JsonException) { }
        }
        // A refresh can return a newer Windows nickname than the one restored at startup.
        var latest=ids.Account?.Last?["nickname"]?.GetValue<string>();
        if (state.SignedIn && !string.IsNullOrWhiteSpace(latest)) state=state with {Nickname=latest};
        Console.WriteLine(Profile.Display(state,friends));
        return 0;
    }
    if (cloud && !test) {
        if(ids.Account==null) return 8;
        return await Cloud.Run(home,paths,ids,lobby.Client,mode,null,ct);
    }
    if (test) {
        if (lobby.ReleaseId != "2.8.1-stable-0") throw new InvalidDataException();
        Directory.CreateDirectory(records.Directory);
        await File.WriteAllTextAsync(Path.Combine(records.Directory,"run-deck.json"),Fake.Run);
    }
    if (mode == "login" || test) {
        if (ids.Account != null) { Console.WriteLine("已绑定账号，请使用同步。"); return 4; }
        var user = test ? "demo" : Console.ReadLine();
        var password = test ? Guid.NewGuid().ToString() : Console.ReadLine();
        if (string.IsNullOrWhiteSpace(user) || string.IsNullOrEmpty(password)) return 5;
        var result = await account.LoginAsync(new AccountLoginRequest {Username=user,Password=password},ct);
        if (result is AccountFull) { Console.WriteLine("账号设备已满，没有替换其他设备。"); return 6; }
        if (result is not AccountSignedIn signed) return 7;
        Console.WriteLine($"登录完成，本地 {signed.Status.Records.Local}，云端 {signed.Status.Records.Cloud}");
    } else if (mode == "sync") {
        if(ids.Account == null) { Console.WriteLine("请先登录。"); return 8; }
        var status = await account.SyncRecordsAsync(ct);
        Console.WriteLine($"本地 {status.Records.Local}，云端 {status.Records.Cloud}，上限 {status.Records.Limit}");
    } else return 2;
    if (test) {
        if(cloud) return await Cloud.Run(home,paths,ids,lobby.Client,mode,fake,ct);
        await account.SyncRecordsAsync(ct);
        var count = (await records.SummariesAsync(ct)).Count;
        Console.WriteLine($"mock uploaded={fake.Uploaded} downloaded={fake.Downloaded} merged={count}");
        if (fake.Uploaded!=1 || fake.Downloaded!=1 || count!=2) return 9;
        var sample=Path.Combine(home,"test.enc");
        var key=Guid.NewGuid().ToString();
        Vault.Save(dir,sample,key);
        try { Vault.Load(dir+"-invalid",sample,key+"x"); return 11; }
        catch (System.Security.Cryptography.AuthenticationTagMismatchException) {}
        var next = new DataPaths(Path.Combine(home,"new-session"));
        Vault.Load(Path.Combine(next.Root,"Lobby"),sample,key);
        if(new LobbyIdentity(next).Account==null || (await new BattleRecordsService(next).SummariesAsync()).Count!=1) return 12;
        Console.WriteLine("vault roundtrip, wrong password and offline history OK");
    }
    return 0;
} catch (Exception e) {
    Console.Error.WriteLine("操作未完成 " + e.GetType().Name);
    if(test) Console.Error.WriteLine(e.StackTrace);
    return 1;
}

finally {
    if(unlocked && mode is ("login" or "sync" or "cloud-upload" or "cloud-restore") && File.Exists(Path.Combine(dir,"account-v1.json")))
        Vault.Save(dir,vault,pass);
}

static LobbyService CreateLobbyService(DataPaths paths, OneClickLanService lan, SpecialSteamService special,
    LanPartyService party, LobbyClient client, LobbyIdentity identity) {
    var positional = new object[] { paths, lan, special, party, null };
    var named = new Dictionary<string, object> { ["client"] = client, ["identity"] = identity };
    foreach (var ctor in typeof(LobbyService).GetConstructors()) {
        var ps = ctor.GetParameters();
        var args = new object[ps.Length];
        bool ok = true;
        for (int i = 0; i < ps.Length; i++) {
            var p = ps[i];
            if (i < positional.Length) args[i] = positional[i];
            else if (named.TryGetValue(p.Name ?? "", out var nv)) args[i] = nv;
            else if (p.HasDefaultValue) args[i] = p.DefaultValue;
            else { ok = false; break; }
        }
        if (ok) return (LobbyService)ctor.Invoke(args);
    }
    throw new MissingMethodException(nameof(LobbyService), ".ctor");
}

sealed class Fake : HttpMessageHandler {
    public const string Run = """{"durationMs":123000,"players":[{"local":true,"hero":"demo","damage":350}]}""";
    public int Uploaded,Downloaded;
    bool authenticated;
    readonly MemoryStream storage=new();
    public string Expected;
    public int Parts;
    public long Size=>storage.Length;
    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage req,CancellationToken ct) {
        var path = req.RequestUri.AbsolutePath;
        Console.WriteLine($"mock {req.Method} {path}");
        if(path.EndsWith("/account/login")) authenticated=true;
        if(path.EndsWith("/account/save/data")){
            var start=req.Headers.TryGetValues("X-EldenNR-Save-Part",out var ranges)?int.Parse(ranges.Single().Split('/')[0]):0;
            return new HttpResponseMessage(System.Net.HttpStatusCode.OK){
                Content=new ByteArrayContent(storage.ToArray(),start,(int)Math.Min(131072,Size-start))};
        }
        if(path.EndsWith("/account/save")){
            if(req.Method==HttpMethod.Put){
                await req.Content.CopyToAsync(storage,ct);
                Parts++;
            }
            var response=Size==0 ? """{"ok":true,"save":null}""" :
                JsonSerializer.Serialize(new {ok=true,save=new {size=Size,sha=Expected,savedAt="2026-12-13T00:00:00Z"}});
            return new HttpResponseMessage(System.Net.HttpStatusCode.OK){Content=new StringContent(response)};
        }
        var body = authenticated ? """{"ok":true,"signedIn":true,"account":{"id":"abcdefghijklmnop","username":"demo","records":{"cloud":1}}}""" : """{"ok":true,"signedIn":false}""";
        if(path.EndsWith("/account/records")) body = """{"ok":true,"runs":[{"file":"run-windows.json"}],"limit":100}""";
        if(path.EndsWith("/account/records") && Uploaded > 0) body = """{"ok":true,"runs":[{"file":"run-windows.json"},{"file":"run-deck.json"}],"limit":100}""";
        if(path.EndsWith("/run-deck.json") && req.Method==HttpMethod.Put) {
            using var gz = new GZipStream(await req.Content.ReadAsStreamAsync(ct),CompressionMode.Decompress);
            using var reader = new StreamReader(gz);
            if(await reader.ReadToEndAsync(ct)==Run) Uploaded++;
            body = """{"ok":true,"kept":true}""";
        }
        if(path.EndsWith("/run-windows.json")) {Downloaded++; body=Run;}
        return new HttpResponseMessage(System.Net.HttpStatusCode.OK){Content=new StringContent(body)};
    }
}
