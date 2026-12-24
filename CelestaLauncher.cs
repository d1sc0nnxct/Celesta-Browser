using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;

// Celesta launcher: opens the browser on the user's profile, then looks for a
// newer release, which the next start offers. Settings live in the browser's own
// defaults (browser/branding/celesta/pref/firefox-branding.js).
internal static class Program
{
    private const string ReleasesLatestUrl = "https://api.github.com/repos/d1sc0nnxct/Celesta-Browser/releases/latest";
    private const string RegistryUninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\Celesta";
    // the version baked into installer\celesta.nsi; used when the registry has none (portable/dev run)
    private const string FallbackVersion = "0.2.5";

    private static readonly string Data = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Celesta");
    // the newest version seen on GitHub, offered on the next start
    private static readonly string UpdateFile = Path.Combine(Data, "update.txt");
    // holds "launcher" or "default": which profile this computer uses (OldProfile)
    private static readonly string ProfileFile = Path.Combine(Data, "profile.txt");

    [STAThread]
    private static void Main(string[] args)
    {
        // .NET Framework programs without a target version offer only TLS 1.0, which GitHub refuses
        ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;

        string root = AppDomain.CurrentDomain.BaseDirectory;
        string browser = FirstExisting(
            Path.Combine(root, @"browser\celesta.exe"),
            Path.Combine(root, @"gecko\obj-ff\dist\bin\celesta.exe"));
        if (browser == null)
        {
            Log("No browser found. Expected browser\\celesta.exe or gecko\\obj-ff\\dist\\bin\\celesta.exe under " + root);
            return;
        }

        // Windows opens a link as: -osint -url <link>. Anything more came out of the
        // link itself and must not become an option.
        if (args.Contains("-osint"))
        {
            if (args.Length != 3 || args[0] != "-osint" || args[1] != "-url") return;
            args = new[] { "-url", args[2] };
        }

        Directory.CreateDirectory(Data);
        // setup cannot replace the files of a running browser
        bool running = IsRunning(browser);
        if (!running && OfferUpdate()) return;

        string arguments = string.Join(" ", args.Select(Quote));
        string profile = OldProfile();
        if (profile != null) arguments = "-profile " + Quote(profile) + " " + arguments;

        var psi = new ProcessStartInfo(browser)
        {
            UseShellExecute = false,
            WorkingDirectory = Path.GetDirectoryName(browser),
            Arguments = arguments
        };

        try { Process.Start(psi); }
        catch (Exception ex) { Log("Could not start Celesta: " + ex.Message); return; }

        if (running) return;   // a link opened in it: no update check each time
        try
        {
            ReleaseInfo? latest = FetchLatestRelease();
            if (latest != null) File.WriteAllText(UpdateFile, latest.Value.Version);
        }
        catch (Exception ex) { Log("update check: " + ex.Message); }
    }

    // Launchers up to 0.2.4 kept a profile of their own. It stays in use on
    // computers where it was used last; everywhere else the browser opens its
    // default profile (null), as it does from a link or a taskbar pin. The first
    // answer is kept, or opening a link in the other one would switch profiles.
    private static string OldProfile()
    {
        string old = Path.Combine(Data, "profile");
        try
        {
            if (!File.Exists(ProfileFile))
            {
                string profiles = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                                               @"Mozilla\Celesta\Profiles");
                DateTime used = LastUsed(old);
                bool newest = used != DateTime.MinValue &&
                    (!Directory.Exists(profiles) || Directory.GetDirectories(profiles).All(p => LastUsed(p) < used));
                File.WriteAllText(ProfileFile, newest ? "launcher" : "default");
            }
            if (File.ReadAllText(ProfileFile).Trim() != "launcher" || !Directory.Exists(old)) return null;
            // those launchers also reset the user's settings on every start
            string userJs = Path.Combine(old, "user.js");
            if (File.Exists(userJs) && File.ReadAllText(userJs).StartsWith("// Celesta defaults, rewritten on every launch."))
                File.Delete(userJs);
            return old;
        }
        catch (Exception ex) { Log("profile: " + ex.Message); return null; }
    }

    private static DateTime LastUsed(string profile)
    {
        string prefs = Path.Combine(profile, "prefs.js");
        return File.Exists(prefs) ? File.GetLastWriteTimeUtc(prefs) : DateTime.MinValue;
    }

    private static bool IsRunning(string browser)
    {
        foreach (Process p in Process.GetProcessesByName(Path.GetFileNameWithoutExtension(browser)))
        {
            try { if (string.Equals(p.MainModule.FileName, browser, StringComparison.OrdinalIgnoreCase)) return true; }
            catch { }   // another user's process, or it just ended
        }
        return false;
    }

    // GitHub Releases is the update source: offers the version the last start
    // saw if it is newer than the installed one. True when setup was started.
    private static bool OfferUpdate()
    {
        try
        {
            string installed = GetInstalledVersion();
            if (!File.Exists(UpdateFile) ||
                new Version(File.ReadAllText(UpdateFile).Trim()) <= new Version(installed)) return false;

            var task = Task.Run(() => FetchLatestRelease());
            if (!task.Wait(3000)) return false;   // offline or slow: never delay a normal launch
            ReleaseInfo? latest = task.Result;
            if (latest == null || new Version(latest.Value.Version) <= new Version(installed)) return false;

            var choice = MessageBox.Show(
                "Celesta " + latest.Value.Version + " is available (you have " + installed + ").\n" +
                "Update now? The download runs in the background and takes a minute or two, then setup opens.",
                "Celesta update", MessageBoxButtons.YesNo, MessageBoxIcon.Information);
            if (choice != DialogResult.Yes) return false;

            string setupPath = Path.Combine(Path.GetTempPath(), "Celesta-Setup-" + latest.Value.Version + ".exe");
            using (var wc = new WebClient())
            {
                wc.Headers.Add("User-Agent", "Celesta-updater");
                wc.DownloadFile(latest.Value.DownloadUrl, setupPath);
            }
            if (Sha256(setupPath) != latest.Value.Sha256)
            {
                File.Delete(setupPath);
                throw new Exception("the downloaded setup does not match its checksum");
            }
            Process.Start(setupPath);   // NSIS prompts for UAC and overwrites this install
            return true;
        }
        catch (Exception ex) { Log("update: " + ex.Message); return false; }
    }

    private static string Sha256(string path)
    {
        using (var sha = SHA256.Create())
        using (var file = File.OpenRead(path))
            return BitConverter.ToString(sha.ComputeHash(file)).Replace("-", "").ToLowerInvariant();
    }

    // Windows' own rules: backslashes count only before a quote
    private static string Quote(string arg)
    {
        return "\"" + Regex.Replace(arg, @"(\\*)(""|$)", "$1$1$2").Replace("\"", "\\\"") + "\"";
    }

    private static string GetInstalledVersion()
    {
        try
        {
            using (var key = Microsoft.Win32.Registry.LocalMachine.OpenSubKey(RegistryUninstallKey))
            {
                var v = key == null ? null : key.GetValue("DisplayVersion") as string;
                if (!string.IsNullOrEmpty(v)) return v;
            }
        }
        catch { }
        return FallbackVersion;   // not installed via the NSIS installer (dev/portable run)
    }

    private struct ReleaseInfo { public string Version; public string DownloadUrl; public string Sha256; }

    private static ReleaseInfo? FetchLatestRelease()
    {
        using (var wc = new WebClient())
        {
            wc.Headers.Add("User-Agent", "Celesta-updater");
            string json = wc.DownloadString(ReleasesLatestUrl);
            var tag = Regex.Match(json, "\"tag_name\"\\s*:\\s*\"v?([0-9.]+)\"");
            var url = Regex.Match(json, "\"browser_download_url\"\\s*:\\s*\"([^\"]+\\.exe)\"");
            var sha = Regex.Match(json, "\"digest\"\\s*:\\s*\"sha256:([0-9a-f]{64})\"");
            if (!tag.Success || !url.Success || !sha.Success) return null;
            return new ReleaseInfo { Version = tag.Groups[1].Value, DownloadUrl = url.Groups[1].Value, Sha256 = sha.Groups[1].Value };
        }
    }

    private static string FirstExisting(params string[] paths)
    {
        foreach (string p in paths) if (File.Exists(p)) return p;
        return null;
    }

    private static void Log(string text)
    {
        try
        {
            File.AppendAllText(Path.Combine(Data, "celesta-launch.log"),
                               DateTime.Now + "  " + text + Environment.NewLine);
        }
        catch { }
    }
}
