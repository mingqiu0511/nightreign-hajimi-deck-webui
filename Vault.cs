using System.IO.Compression;
using System.Security.Cryptography;

// Only the original launcher's isolated Lobby directory is archived.
static class Vault {
    static byte[] Key(string pass, byte[] salt) =>
        Rfc2898DeriveBytes.Pbkdf2(pass,salt,600000,HashAlgorithmName.SHA256,32);

    public static void Save(string dir,string file,string pass) {
        if (!Directory.Exists(dir)) return;
        using var stream = new MemoryStream();
        ZipFile.CreateFromDirectory(dir,stream,CompressionLevel.Fastest,false);
        byte[] plain=stream.ToArray(), salt=RandomNumberGenerator.GetBytes(16);
        byte[] nonce=RandomNumberGenerator.GetBytes(12), tag=new byte[16], cipher=new byte[plain.Length];
        using var aes = new AesGcm(Key(pass,salt),16);
        aes.Encrypt(nonce,plain,cipher,tag);
        string pending=file+"."+Guid.NewGuid().ToString("N");
        using(var fs=new FileStream(pending,FileMode.CreateNew,FileAccess.Write)){
            fs.Write(salt); fs.Write(nonce); fs.Write(tag); fs.Write(cipher);
            fs.Flush(true);
        }
        if(File.Exists(file)) File.Replace(pending,file,file+".bak");
        else File.Move(pending,file);
    }

    public static void Load(string dir,string file,string pass) {
        var data=File.ReadAllBytes(file);
        if(data.Length<44) throw new InvalidDataException();
        byte[] plain=new byte[data.Length-44];
        using var aes=new AesGcm(Key(pass,data[..16]),16);
        aes.Decrypt(data[16..28],data[44..],data[28..44],plain);
        using var stream=new MemoryStream(plain);
        ZipFile.ExtractToDirectory(stream,dir);
    }
}
