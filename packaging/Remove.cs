using System;
using System.IO;
using System.Windows.Forms;
using Microsoft.Win32;
using System.Diagnostics;
using System.Reflection;
[assembly: AssemblyTitle("卸载自律")]
[assembly: AssemblyProduct("自律")]
[assembly: AssemblyVersion("1.3.0.0")]
[assembly: AssemblyFileVersion("1.3.0.0")]
[assembly: AssemblyInformationalVersion("1.3.0")]
class Remove {
 const string Key=@"Software\Microsoft\Windows\CurrentVersion\Uninstall\ZiluDesktop";
 const string Run=@"Software\Microsoft\Windows\CurrentVersion\Run";
 [STAThread] static void Main(){
 Application.EnableVisualStyles();
 try{
 var dir=Registry.GetValue("HKEY_CURRENT_USER\\"+Key,"InstallLocation","") as string; if(String.IsNullOrEmpty(dir))return;
 string app=Path.Combine(dir,"自律.exe");
 using(var k=Registry.CurrentUser.OpenSubKey(Key)){
 if(k==null||!String.Equals(dir,k.GetValue("InstallLocation") as string,StringComparison.OrdinalIgnoreCase))throw new Exception("未找到此位置的安装记录。");
 if(MessageBox.Show("卸载 "+app+" ？\n你的方案、名单和定时设置将保留。","卸载自律",MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return;
 foreach(var proc in Process.GetProcessesByName("自律")){
 if(String.Equals(proc.MainModule.FileName,app,StringComparison.OrdinalIgnoreCase))throw new Exception("请先在托盘菜单中退出自律。");}
 if(File.Exists(app))File.Delete(app);
 using(var run=Registry.CurrentUser.OpenSubKey(Run,true)){
 if(run!=null && String.Equals(run.GetValue("ZiluDesktop") as string,"\""+app+"\" --tray",StringComparison.OrdinalIgnoreCase)) run.DeleteValue("ZiluDesktop",false);}
 dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
 foreach(string key in new[]{"DesktopLink","StartLink"}){
 string link=k.GetValue(key) as string;
 if(!String.IsNullOrEmpty(link)&&File.Exists(link)&&link.EndsWith(".lnk",StringComparison.OrdinalIgnoreCase)){
 dynamic s=shell.CreateShortcut(link);
 if(String.Equals((string)s.TargetPath,app,StringComparison.OrdinalIgnoreCase))File.Delete(link);
 }}
 }
 Registry.CurrentUser.DeleteSubKey(Key,false);
 MessageBox.Show("已卸载自律。个人设置已保留。","自律");
 }catch(Exception e){MessageBox.Show(e.Message,"卸载自律");}
 }
}
