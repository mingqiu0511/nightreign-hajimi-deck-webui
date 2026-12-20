using NightreignModLauncher.Core.Models;
using System.Text.Json;

sealed class Offline : HttpMessageHandler {
    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage req,CancellationToken ct)
        => throw new HttpRequestException("offline");
}

static class Profile {
    // Only fields rendered by the launcher cross the process boundary.
    public static string Display(AccountStatus s,FriendsSnapshot f) => JsonSerializer.Serialize(new {
        s.SignedIn,s.Online,s.Username,s.Nickname,s.CreatedAt,
        Records=new {s.Records.Local,s.Records.Cloud,s.Records.Limit,s.Records.SyncedAt,s.Records.Syncing},
        s.DeviceLimit,s.Picks,
        Devices=s.Devices.Select(x=>new{x.Name,x.Here,x.LastSeen}),
        Skins=s.Skins.Select(x=>new{x.Name,x.Since}),
        Tier=s.Sponsor?.Tier,Title=s.Sponsor?.Look?.TitleText,
        Friends=f?.SignedIn==true ? new {Count=f.Friends.Count,Online=f.Friends.Count(x=>x.State!="offline"),Pending=f.Incoming.Count,f.Code}:null,
        Avatar=s.AvatarUrl is { Length: < 3000000 } url && url.StartsWith("data:image/") ? url : null
    });
}

sealed class ReadOnlyAccount : DelegatingHandler {
    public ReadOnlyAccount():base(new HttpClientHandler{AllowAutoRedirect=false}){}
    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken ct) {
        if(request.Method!=HttpMethod.Get)throw new HttpRequestException("read only");
        return base.SendAsync(request,ct);
    }
}
