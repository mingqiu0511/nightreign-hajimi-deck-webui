using System.Text.Json;
using System.Security.Cryptography;
using System.Text;
using NightreignModLauncher.Infrastructure;
using NightreignModLauncher.Infrastructure.Services;
using NightreignModLauncher.Core.Models;

// The service receives only an isolated copy in the per-operation RAM directory.
static class Cloud {
    public static async Task<int> Run(string home, DataPaths paths, LobbyIdentity ids,
            LobbyClient client, string mode, Fake fake, CancellationToken ct,
            string expected=null, Action<string> statusOutput=null) {
        var root=Path.Combine(home,"cloud");
        var id=Directory.GetDirectories(root).Select(Path.GetFileName).Single(s=>s.Length>0 && s.All(char.IsAsciiDigit));
        SaveFileService Open(string directory)=>new SaveFileService(paths,directory,()=>false,Path.Combine(home,"coop.ini"),()=>id);
        var service=Open(root);
        var files=service.CurrentCloudFiles() ?? throw new InvalidDataException();
        if (Path.GetFileName(files.Save)!="NR0000.sixp218") throw new InvalidDataException();
        var cloud=new CloudSaveService(ids,client,()=>service);
        if(mode=="cloud-test"){
            var before=await service.ReadCloudLocalAsync(ct) ?? throw new InvalidDataException();
            fake.Expected=before.Sha;
            async Task<string> Revision(){
                string output=null;
                var rc=await Run(home,paths,ids,client,"cloud-status",fake,ct,null,s=>output=s);
                if(rc!=0) throw new InvalidDataException("mock status "+rc);
                using var doc=JsonDocument.Parse(output);
                return doc.RootElement.GetProperty("revision").GetString();
            }
            var first=await Revision();
            if(await Run(home,paths,ids,client,"cloud-upload",fake,ct,first)!=0 || fake.Size==0) return 15;
            var second=await Revision();
            // Mutate the isolated copy only. Verify the response restores the original.
            File.WriteAllText(files.Relics,"offline test only");
            if((await cloud.StatusAsync(ct)).Same) return 16;
            if(await Run(home,paths,ids,client,"cloud-restore",fake,ct,second)!=19) return 22;
            if(await Run(home,paths,ids,client,"cloud-restore",fake,ct,await Revision())!=0) return 23;
            var after=await Open(Path.Combine(home,"restored")).ReadCloudLocalAsync(ct);
            if(after?.Sha!=before.Sha) return 17;
            if(File.ReadAllText(files.Relics)!="offline test only") return 24;
            Console.WriteLine($"cloud round trip OK chunks={fake.Parts} chars={after.Copy.Characters.Count}");
            return 0;
        }
        var status=await cloud.StatusAsync(ct);
        if (!status.SignedIn || !status.Online) return 18;
        var local=await service.ReadCloudLocalAsync(ct);
        var remote=(await client.SendAsync(HttpMethod.Get,"account/save",null,ct))["save"];
        var remoteSha=remote?["sha"]?.GetValue<string>();
        if ((remote!=null)!=(status.Cloud!=null) || (remote!=null && string.IsNullOrEmpty(remoteSha))) return 19;
        if(status.Cloud!=null && (status.Cloud.SavedAt!=remote["savedAt"]?.GetValue<string>() ||
            status.Cloud.UploadedAt!=(remote["uploadedAt"]?.GetValue<string>()??""))) return 19;
        string revision=Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(
            JsonSerializer.Serialize(new {status.Cloud,remoteSha,local?.Sha}))));
        if(mode=="cloud-status"){
            (statusOutput ?? Console.WriteLine)(JsonSerializer.Serialize(new {
                revision,status.Same,localTime=status.Local?.SavedAt,remoteTime=status.Cloud?.SavedAt,
                remoteRevision=remoteSha==null ? null : Convert.ToHexString(SHA256.HashData(
                    Encoding.UTF8.GetBytes(JsonSerializer.Serialize(new {status.Cloud,remoteSha})))),
                verifiedSame=remoteSha!=null && status.Same && remoteSha==local?.Sha,
                uploaded=status.Cloud?.UploadedAt,localCount=status.Local?.Characters.Count,
                remoteCount=status.Cloud?.Characters.Count,exists=status.Cloud!=null,
                extras=local?.Extras.Keys.ToArray()
            }));
            return 0;
        }
        if((expected??Console.ReadLine())!=revision) return 19;
        if(mode=="cloud-upload"){
            if(local==null) return 20;
            var sent=await cloud.UploadAsync(ct);
            var check=(await client.SendAsync(HttpMethod.Get,"account/save",null,ct))["save"];
            return sent.Same && sent.Cloud!=null && check?["sha"]?.GetValue<string>()==local.Sha ? 0:21;
        }
        if(mode!="cloud-restore" || status.Cloud==null) return 20;
        // Never let pre-existing sidecars masquerade as downloaded data.
        var destination=Path.Combine(home,"restored");
        if(Directory.Exists(destination)) return 19;
        Directory.CreateDirectory(Path.Combine(destination,id));
        var clean=Open(destination);
        var downloaded=await new CloudSaveService(ids,client,()=>clean).RestoreAsync(ct);
        var received=await clean.ReadCloudLocalAsync(ct);
        if (!downloaded.Same || received?.Sha!=remoteSha ||
            JsonSerializer.Serialize(downloaded.Cloud)!=JsonSerializer.Serialize(status.Cloud)) return 19;
        return 0;
    }
}
