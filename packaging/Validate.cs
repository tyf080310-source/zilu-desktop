using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;

// Read-only release verification. Do not instantiate Setup or start any EXE.
class Verify {
    static readonly Version Expected = new Version(1, 3, 0, 0);

    static Stream Resource(Assembly assembly, string name) {
        var stream = assembly.GetManifestResourceStream(name);
        if (stream == null || stream.Length == 0)
            throw new InvalidDataException("缺少安装资源 " + name);
        return stream;
    }

    static int Main(string[] args) {
        try {
            var file = Path.GetFullPath(args.Length == 0 ? @"dist\自律安装包.exe" : args[0]);
            var setup = Assembly.ReflectionOnlyLoadFrom(file);
            if (setup.GetName().Version != Expected)
                throw new InvalidDataException("安装包版本不正确。");
            var exe = Path.Combine(Path.GetDirectoryName(file), "自律.exe");
            using (var app = Resource(setup, "app"))
            using (var original = File.OpenRead(exe))
            using (var sha = SHA256.Create()) {
                if (app.Length != original.Length ||
                    !sha.ComputeHash(app).SequenceEqual(sha.ComputeHash(original)))
                    throw new InvalidDataException("内嵌程序与独立版不一致。");
            }
            using (var remove = Resource(setup, "remove"))
            using (var memory = new MemoryStream()) {
                remove.CopyTo(memory);
                if (Assembly.ReflectionOnlyLoad(memory.ToArray()).GetName().Version != Expected)
                    throw new InvalidDataException("卸载程序版本不正确。");
            }
            using (var art = Resource(setup, "art"))
            using (var image = Image.FromStream(art)) {
                if (image.RawFormat.Guid != ImageFormat.Png.Guid)
                    throw new InvalidDataException("安装向导图像应为 PNG。");
                Console.WriteLine("Artwork: {0} x {1}", image.Width, image.Height);
            }
            Console.WriteLine("PASS: v1.3.0 installer, embedded application, uninstaller and artwork.");
            return 0;
        } catch (Exception error) {
            Console.Error.WriteLine(error.Message);
            return 1;
        }
    }
}
