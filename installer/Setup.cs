// VoxShift-Setup.exe : copie VoxShift, lance « Installer VoxShift.bat » sans console et affiche l'avancement.
// Compilé par build.ps1 avec le compilateur fourni avec Windows (C# 5, .NET Framework 4.8).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("Installation de VoxShift")]
[assembly: AssemblyProduct("VoxShift")]

static class Installer
{
    public static string DefaultDir()
    {
        string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "VoxShift");
        // faiss ne sait pas ouvrir un fichier dont le chemin contient un accent
        return IsAscii(dir) ? dir : Path.Combine(Path.GetPathRoot(Environment.SystemDirectory), "VoxShift");
    }

    static bool IsAscii(string s) { return s.All(c => c < 128); }

    /// Renvoie un message si le dossier ne convient pas, sinon null.
    public static string Problem(string dir)
    {
        try
        {
            if (!Path.IsPathRooted(dir) || dir.Length < 4) return "Choisis un dossier complet, par exemple C:\\VoxShift.";
            if (!IsAscii(dir) || dir.IndexOfAny("%!&^\"".ToCharArray()) >= 0)
                return "Choisis un dossier sans accent ni caractère spécial, par exemple C:\\VoxShift.";
            if (dir.Length > 90) return "Ce chemin est trop long, choisis un dossier plus court.";
            string venv = Path.Combine(dir, ".venv", "Scripts", "pythonw.exe");
            if (File.Exists(venv))
                try { using (File.Open(venv, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) { } }
                catch (IOException) { return "VoxShift est ouvert. Ferme-le puis réessaie."; }
            else
            {
                if (Directory.Exists(dir) && Directory.EnumerateFileSystemEntries(dir).Any()
                    && !File.Exists(Path.Combine(dir, "app", "main.py")))
                    return "Ce dossier contient déjà autre chose. Choisis un dossier vide.";
                if (new DriveInfo(Path.GetPathRoot(dir)).AvailableFreeSpace < 10L << 30)
                    return "Il faut au moins 10 Go libres sur ce disque.";
            }
            Directory.CreateDirectory(dir);
            string probe = Path.Combine(dir, ".essai");
            File.WriteAllText(probe, "");
            File.Delete(probe);
            return null;
        }
        catch (Exception e) { return "Ce dossier n'est pas utilisable : " + e.Message; }
    }

    public static void Extract(string dir)
    {
        string root = Path.GetFullPath(dir).TrimEnd('\\') + "\\";
        using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("app.zip"))
        using (ZipArchive zip = new ZipArchive(s))
            foreach (ZipArchiveEntry e in zip.Entries)
            {
                if (e.Name == "") continue;
                string rel = e.FullName.Substring("VoxShift/".Length).Replace('/', '\\');
                string dst = Path.GetFullPath(root + rel);
                if (!dst.StartsWith(root, StringComparison.OrdinalIgnoreCase)) throw new IOException("Archive invalide.");
                Directory.CreateDirectory(Path.GetDirectoryName(dst));
                e.ExtractToFile(dst, true);
            }
    }

    public static Process Start(string dir, bool shortcuts, Action<string> line)
    {
        ProcessStartInfo i = new ProcessStartInfo("cmd.exe", "/d /c \"\"" + Path.Combine(dir, "Installer VoxShift.bat") + "\"\"");
        i.WorkingDirectory = dir;
        i.UseShellExecute = false;
        i.CreateNoWindow = true;
        i.RedirectStandardInput = i.RedirectStandardOutput = i.RedirectStandardError = true;
        i.StandardOutputEncoding = i.StandardErrorEncoding = new UTF8Encoding(false);
        i.EnvironmentVariables["VOXSHIFT_SETUP"] = "1";
        i.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        if (!shortcuts) i.EnvironmentVariables["VOXSHIFT_NO_SHORTCUTS"] = "1";
        Process p = new Process();
        p.StartInfo = i;
        p.OutputDataReceived += delegate(object o, DataReceivedEventArgs a) { if (a.Data != null) line(a.Data); };
        p.ErrorDataReceived += delegate(object o, DataReceivedEventArgs a) { if (a.Data != null) line(a.Data); };
        p.Start();
        p.StandardInput.Close();        // les « pause » et questions du script n'attendent personne
        p.BeginOutputReadLine();
        p.BeginErrorReadLine();
        return p;
    }

    public static void Register(string dir)
    {
        using (RegistryKey k = Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\VoxShift"))
        {
            k.SetValue("DisplayName", "VoxShift");
            k.SetValue("Publisher", "kirawssss");
            k.SetValue("DisplayIcon", Path.Combine(dir, "assets", "voxshift.ico"));
            k.SetValue("InstallLocation", dir);
            k.SetValue("UninstallString", "\"" + Path.Combine(dir, "Desinstaller VoxShift.bat") + "\"");
            k.SetValue("NoModify", 1);
            k.SetValue("NoRepair", 1);
        }
    }

    public static void Kill(Process p)
    {
        ProcessStartInfo i = new ProcessStartInfo("taskkill.exe", "/PID " + p.Id + " /T /F");
        i.UseShellExecute = false;
        i.CreateNoWindow = true;
        using (Process k = Process.Start(i)) k.WaitForExit(10000);
    }
}

class SetupForm : Form
{
    static readonly Color Back = Color.FromArgb(13, 13, 20), Card = Color.FromArgb(28, 28, 43), Fore = Color.FromArgb(231, 231, 240),
        Dim = Color.FromArgb(150, 150, 178), Accent = Color.FromArgb(139, 92, 246);
    static readonly string[] Steps = { "PyTorch pour la carte graphique (environ 3 Go)", "Autres composants", "Modèles de base (environ 400 Mo)", "Raccourcis et micro virtuel" };
    readonly TextBox dir = new TextBox(), log = new TextBox();
    readonly Button browse = new Button(), go = new Button();
    readonly ProgressBar bar = new ProgressBar();
    readonly Label status = new Label();
    readonly List<string> lines = new List<string>();
    Process proc;
    StreamWriter file;
    int step;
    bool done, cancelled;

    public SetupForm()
    {
        SuspendLayout();
        AutoScaleDimensions = new SizeF(96, 96);
        AutoScaleMode = AutoScaleMode.Dpi;
        Text = "Installation de VoxShift";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        ClientSize = new Size(560, 440);
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Back;
        ForeColor = Fore;
        Font = new Font("Segoe UI", 9.5f);

        Label title = new Label();
        title.Text = "VoxShift";
        title.Font = new Font("Segoe UI", 20f, FontStyle.Bold);
        title.SetBounds(22, 16, 500, 42);
        Label intro = new Label();
        intro.ForeColor = Dim;
        intro.Text = "Voice changer IA en temps réel. L'installation télécharge environ 3,5 Go et prend 10 à 15 minutes. "
                   + "Si Windows demande une autorisation, c'est pour VB-Cable, le micro virtuel.";
        intro.SetBounds(24, 62, 512, 46);
        Label where = new Label();
        where.Text = "Dossier d'installation";
        where.SetBounds(24, 116, 300, 20);
        dir.Text = Installer.DefaultDir();
        dir.BackColor = Card;
        dir.ForeColor = Fore;
        dir.BorderStyle = BorderStyle.FixedSingle;
        dir.SetBounds(24, 140, 400, 26);
        Style(browse, "Parcourir…", Card);
        browse.SetBounds(434, 138, 102, 30);
        browse.Click += delegate
        {
            using (FolderBrowserDialog d = new FolderBrowserDialog())
                if (d.ShowDialog(this) == DialogResult.OK)
                    dir.Text = Path.GetFileName(d.SelectedPath) == "VoxShift" ? d.SelectedPath : Path.Combine(d.SelectedPath, "VoxShift");
        };
        Style(go, "Installer", Accent);
        go.Font = new Font("Segoe UI", 11f, FontStyle.Bold);
        go.SetBounds(24, 184, 512, 44);
        go.Click += delegate { Go(); };
        status.SetBounds(24, 242, 512, 22);
        bar.SetBounds(24, 268, 512, 12);
        bar.Maximum = 1000;
        log.Multiline = log.ReadOnly = true;
        log.ScrollBars = ScrollBars.Vertical;
        log.BackColor = Card;
        log.ForeColor = Dim;
        log.BorderStyle = BorderStyle.None;
        log.Font = new Font("Consolas", 8.5f);
        log.SetBounds(24, 292, 512, 128);
        Controls.AddRange(new Control[] { title, intro, where, dir, browse, go, status, bar, log });
        if (!File.Exists(Path.Combine(Environment.SystemDirectory, "nvcuda.dll")))
        {
            status.ForeColor = Color.FromArgb(251, 191, 36);
            status.Text = "⚠ Aucune carte NVIDIA détectée : VoxShift sera trop lent sur ce PC.";
        }
        AcceptButton = go;
        ResumeLayout(false);
        PerformAutoScale();
    }

    static void Style(Button b, string text, Color back)
    {
        b.Text = text;
        b.BackColor = back;
        b.ForeColor = Color.White;
        b.FlatStyle = FlatStyle.Flat;
        b.FlatAppearance.BorderSize = 0;
    }

    void Go()
    {
        if (done)
        {
            ProcessStartInfo i = new ProcessStartInfo(Path.Combine(dir.Text, ".venv", "Scripts", "pythonw.exe"),
                "\"" + Path.Combine(dir.Text, "app", "main.py") + "\"");
            i.WorkingDirectory = dir.Text;
            i.UseShellExecute = false;
            Process.Start(i);
            Close();
            return;
        }
        dir.Text = dir.Text.Trim().TrimEnd('\\');
        string problem = Installer.Problem(dir.Text);
        if (problem != null) { MessageBox.Show(this, problem, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning); return; }
        go.Enabled = browse.Enabled = dir.Enabled = false;
        go.Text = "Installation en cours…";
        go.BackColor = Card;
        status.ForeColor = Fore;
        status.Text = "Copie de VoxShift et préparation de Python…";
        bar.Value = 10;
        step = 0;
        log.Clear();
        try
        {
            Installer.Extract(dir.Text);
            file = new StreamWriter(Path.Combine(dir.Text, "installation.log"), false, new UTF8Encoding(false));
            Process p = proc = Installer.Start(dir.Text, true, Line);
            new Thread(delegate() { p.WaitForExit(); int code = p.ExitCode; Ui(delegate { Finished(code); }); }) { IsBackground = true }.Start();
        }
        catch (Exception e) { log.AppendText(e.Message); Finished(1); }
    }

    void Ui(Action a) { try { BeginInvoke(a); } catch (InvalidOperationException) { } }

    void Line(string s) { Ui(delegate { Show(s); }); }

    void Show(string s)
    {
        // avancement brut de pip : « Progress 1234 of 5678 »
        Match m = Regex.Match(s, @"^\s*Progress (\d+) of (\d+)");
        if (m.Success)
        {
            double part = double.Parse(m.Groups[1].Value) / Math.Max(1, double.Parse(m.Groups[2].Value));
            if (step == 1 && double.Parse(m.Groups[2].Value) > 1e9)
            {
                bar.Value = 50 + (int)(550 * part);
                status.Text = "Étape 1 sur 4 : " + Steps[0] + ", " + (int)(100 * part) + " %";
            }
            return;
        }
        m = Regex.Match(s, @"^\[(\d)/4\]");
        if (m.Success)
        {
            step = m.Groups[1].Value[0] - '0';
            bar.Value = new int[] { 50, 700, 850, 960 }[step - 1];
            status.Text = "Étape " + step + " sur 4 : " + Steps[step - 1] + "…";
        }
        if (file != null) file.WriteLine(s);
        if (s.Trim() != "") log.AppendText(s.TrimEnd() + "\r\n");
    }

    void Finished(int code)
    {
        proc = null;
        if (file != null) { file.Dispose(); file = null; }
        if (cancelled) return;
        go.Enabled = true;
        go.BackColor = Accent;
        if (code == 0)
        {
            try { Installer.Register(dir.Text); } catch (Exception e) { log.AppendText(e.Message); }
            done = true;
            bar.Value = bar.Maximum;
            status.Text = "C'est installé ! Si VB-Cable vient d'être ajouté, redémarre le PC avant d'utiliser VoxShift.";
            go.Text = "Lancer VoxShift";
        }
        else
        {
            browse.Enabled = dir.Enabled = true;
            bar.Value = 0;
            status.ForeColor = Color.FromArgb(252, 165, 165);
            status.Text = "L'installation a échoué. Vérifie ta connexion puis réessaie, elle reprendra.";
            go.Text = "Réessayer";
        }
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        if (proc != null)
        {
            if (e.CloseReason == CloseReason.UserClosing && MessageBox.Show(this, "Arrêter l'installation ? Tu pourras la relancer plus tard.",
                    Text, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) { e.Cancel = true; return; }
            cancelled = true;
            if (proc != null) Installer.Kill(proc);
        }
        base.OnFormClosing(e);
    }
}

static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        // VoxShift-Setup.exe /test C:\dossier : installe sans fenêtre, sans raccourci ni registre
        if (args.Length == 2 && args[0] == "/test")
        {
            string problem = Installer.Problem(args[1]);
            using (StreamWriter w = new StreamWriter(args[1].TrimEnd('\\') + ".log", false, new UTF8Encoding(false)))
            {
                w.AutoFlush = true;
                if (problem != null) { w.WriteLine(problem); return 2; }
                Installer.Extract(args[1]);
                using (Process p = Installer.Start(args[1], false, delegate(string s) { lock (w) w.WriteLine(s); }))
                {
                    p.WaitForExit();
                    return p.ExitCode;
                }
            }
        }
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new SetupForm());
        return 0;
    }
}
