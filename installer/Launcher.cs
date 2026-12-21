// VoxShift.exe : ouvre l'appli avec le Python du dossier, puis se ferme aussitôt
// (il ne reste pas ouvert, sinon les mises à jour ne pourraient pas le remplacer).
using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("VoxShift")]
[assembly: AssemblyProduct("VoxShift")]

static class Launcher
{
    [STAThread]
    static int Main(string[] args)
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(root, ".venv", "Scripts", "pythonw.exe"), app = Path.Combine(root, "app", "main.py");
        string setup = Path.Combine(root, "Installer VoxShift.bat");
        try
        {
            if (!File.Exists(app))
            {
                Say("VoxShift.exe doit rester dans le dossier VoxShift.\nPour l'installer sur un autre PC, utilise VoxShift-Setup.exe.");
                return 1;
            }
            if (!File.Exists(python))
            {
                if (MessageBox.Show("VoxShift n'est pas encore installé. Lancer l'installation ?", "VoxShift",
                        MessageBoxButtons.YesNo, MessageBoxIcon.Question) == DialogResult.Yes)
                    Process.Start(new ProcessStartInfo(setup) { WorkingDirectory = root, UseShellExecute = true });
                return 1;
            }
            string rest = string.Concat(args.Select(a => " \"" + a.Replace("\"", "") + "\""));
            Process.Start(new ProcessStartInfo(python, "\"" + app + "\"" + rest) { WorkingDirectory = root, UseShellExecute = false });
            return 0;
        }
        catch (Exception e)
        {
            Say("VoxShift n'a pas pu s'ouvrir : " + e.Message);
            return 1;
        }
    }

    static void Say(string text) { MessageBox.Show(text, "VoxShift", MessageBoxButtons.OK, MessageBoxIcon.Warning); }
}
