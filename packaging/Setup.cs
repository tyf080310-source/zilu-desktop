using System;
using System.IO;
using System.Windows.Forms;
using System.Drawing;
using System.Reflection;
using Microsoft.Win32;
using System.Diagnostics;
[assembly: AssemblyTitle("自律安装包")]
[assembly: AssemblyProduct("自律")]
[assembly: AssemblyVersion("1.3.6.0")]
[assembly: AssemblyFileVersion("1.3.6.0")]
[assembly: AssemblyInformationalVersion("1.3.6")]
class Setup:Form{
 const string Key=@"Software\Microsoft\Windows\CurrentVersion\Uninstall\ZiluDesktop";
 const string Run=@"Software\Microsoft\Windows\CurrentVersion\Run";
 static string Data=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ZiluDesktop");
 static string Old=Registry.GetValue("HKEY_CURRENT_USER\\"+Key,"InstallLocation","") as string??"";
 TextBox path=new TextBox();
 CheckBox desk=new CheckBox(),auto=new CheckBox();
 Button install;
 static readonly Color Ink=Color.FromArgb(37,37,34);
 void Place(Control c,int x,int y,int w,int h,string title){
  c.SetBounds(x,y,w,h);
  c.Text=title;Controls.Add(c);
 }
 Button B(string title,int x,int y,int w,bool primary){
  var b=new Button();
  b.FlatStyle=FlatStyle.Flat;b.FlatAppearance.BorderSize=0;
  b.BackColor=primary?Ink:Color.FromArgb(235,233,226);
  b.ForeColor=primary?Color.White:Ink;
  b.Cursor=Cursors.Hand;Place(b,x,y,w,36,title);return b;
 }
 public Setup(){
  Text="自律 v1.3.6 · 安装";Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
  Font=new Font("Microsoft YaHei UI",10);ForeColor=Ink;
  BackColor=Color.FromArgb(248,247,243);
  AutoScaleMode=AutoScaleMode.None;
  ClientSize=new Size(695,405);
  FormBorderStyle=FormBorderStyle.FixedSingle;MaximizeBox=false;StartPosition=FormStartPosition.CenterScreen;
  var art=new PictureBox();
  art.SizeMode=PictureBoxSizeMode.Zoom;
  using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("art"))
  using(var image=Image.FromStream(stream)){art.Image=new Bitmap(image);}
  art.Disposed+=delegate{art.Image.Dispose();};
  Place(art,48,114,176,176,"");
  var name=new Label();name.Font=new Font("Microsoft YaHei UI",21,FontStyle.Regular);Place(name,268,26,392,48,"自律  v1.3.6");
  Place(new Label(),271,86,385,28,"安装位置");
  path.Font=new Font("Microsoft YaHei UI",11);Place(path,274,119,291,34,Old.Length>0?Old:(Directory.Exists(@"D:\")?@"D:\软件\自律":Path.Combine(Data,"App")));
  B("浏览…",575,115,86,false).Click+=delegate{
   using(var d=new FolderBrowserDialog()){
    d.Description="选择自律的安装文件夹";
    if(d.ShowDialog()==DialogResult.OK)path.Text=d.SelectedPath;
   }
  };
  Place(desk,275,171,385,28,"创建桌面快捷方式");desk.Checked=true;
  Place(auto,275,206,390,28,"开机自启，仅驻留托盘");auto.Checked=Old.Length>0 && String.Equals(Registry.GetValue("HKEY_CURRENT_USER\\"+Run,"ZiluDesktop","") as string,"\""+Path.Combine(Old,"自律.exe")+"\" --tray",StringComparison.OrdinalIgnoreCase);
  var hint=new Label();hint.ForeColor=Color.FromArgb(100,100,94);hint.Font=new Font("Microsoft YaHei UI",9);
  Place(hint,271,256,400,64,"方案、名单和定时设置单独保存，更新时保留。\n启动程序不会自动开始锁机。");
  var cancel=B("取消",439,332,90,false);CancelButton=cancel;cancel.Click+=delegate{Close();};
  install=B(Old.Length>0?"更新自律":"安装自律",539,332,122,true);
  install.Click+=delegate{try{install.Enabled=false;UseWaitCursor=true;Install();UseWaitCursor=false;MessageBox.Show("安装完成。可从开始菜单打开自律。","自律 v1.3.6");Close();}
   catch(Exception e){UseWaitCursor=false;install.Enabled=true;MessageBox.Show(e.Message,"未完成安装",MessageBoxButtons.OK,MessageBoxIcon.Warning);}};
  using(var g=CreateGraphics()){float f=Math.Min(g.DpiX/96f,Math.Min(Screen.PrimaryScreen.WorkingArea.Width/740f,Screen.PrimaryScreen.WorkingArea.Height/465f));if(f!=1)Scale(new SizeF(f,f));}
 }
 static void WriteResource(string id,string dest){
  var tmp=dest+"."+Guid.NewGuid().ToString("N")+".tmp";
  try{
   using(var s=Assembly.GetExecutingAssembly().GetManifestResourceStream(id))
   using(var o=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write)){s.CopyTo(o);}
   if(File.Exists(dest))File.Replace(tmp,dest,null);else File.Move(tmp,dest);
  }finally{if(File.Exists(tmp))File.Delete(tmp);}
 }
 static string Link(Environment.SpecialFolder place,string exe){
  dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
  string dir=Environment.GetFolderPath(place);
  Directory.CreateDirectory(dir);
  foreach(string file in new[]{"自律.lnk","自律 v1.1.0.lnk","自律 v1.2.0.lnk","自律 v1.3.0.lnk","自律 v1.3.1.lnk","自律 v1.3.2.lnk","自律 v1.3.3.lnk","自律 v1.3.4.lnk","自律 v1.3.5.lnk","自律 v1.3.6.lnk","自律 · 专注桌面.lnk"}){
   string name=Path.Combine(dir,file);
   dynamic s=shell.CreateShortcut(name);
   if(File.Exists(name)&&!String.Equals((string)s.TargetPath,exe,StringComparison.OrdinalIgnoreCase)&&!String.Equals((string)s.TargetPath,Path.Combine(Old,"自律.exe"),StringComparison.OrdinalIgnoreCase))continue;
   s.TargetPath=exe;s.WorkingDirectory=Path.GetDirectoryName(exe);s.IconLocation=exe+",0";s.Arguments="";s.WindowStyle=1;s.Description="自律";s.Save();return name;
  }
  throw new IOException("快捷方式名称已被占用。");
 }
 void Install(){
  string raw=path.Text.Trim();
  if(raw.Length<3||raw[1]!=':'||raw[2]!='\\')throw new IOException("请选择本机磁盘上的完整路径。");
  var dir=new DirectoryInfo(raw).FullName;
  if(dir.Length<=3)throw new IOException("请为自律选择单独的文件夹。");
  string exe=Path.Combine(dir,"自律.exe"),un=Path.Combine(Data,"卸载自律.exe");
  bool same=String.Equals(Path.Combine(Old,"自律.exe"),exe,StringComparison.OrdinalIgnoreCase);
  if(File.Exists(exe)&&!same)throw new IOException("该目录已有同名程序。请选择其他文件夹。");
  foreach(var p in Process.GetProcessesByName("自律"))if(String.Equals(p.MainModule.FileName,exe,StringComparison.OrdinalIgnoreCase)||String.Equals(p.MainModule.FileName,Path.Combine(Old,"自律.exe"),StringComparison.OrdinalIgnoreCase))throw new IOException("请先退出正在运行的自律，包括系统托盘中的自律。");
  Directory.CreateDirectory(dir);Directory.CreateDirectory(Data);
  WriteResource("remove",un);WriteResource("app",exe);
  using(var k=Registry.CurrentUser.CreateSubKey(Key)){
   k.SetValue("DisplayName","自律");k.SetValue("DisplayVersion","1.3.6");k.SetValue("InstallLocation",dir);
   k.SetValue("DisplayIcon",exe+",0");k.SetValue("UninstallString","\""+un+"\"");
   k.SetValue("NoModify",1);k.SetValue("NoRepair",1);
   k.SetValue("EstimatedSize",(int)(new FileInfo(exe).Length/1024));
   k.SetValue("StartLink",Link(Environment.SpecialFolder.Programs,exe));
   if(desk.Checked)k.SetValue("DesktopLink",Link(Environment.SpecialFolder.DesktopDirectory,exe));
  }
  using(var k=Registry.CurrentUser.CreateSubKey(Run)){
   if(auto.Checked)k.SetValue("ZiluDesktop","\""+exe+"\" --tray");
   else if(Old.Length>0&&String.Equals(k.GetValue("ZiluDesktop") as string,"\""+Path.Combine(Old,"自律.exe")+"\" --tray",StringComparison.OrdinalIgnoreCase))k.DeleteValue("ZiluDesktop",false);
  }
 }
 [STAThread] static void Main(){
  Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
  try{Application.Run(new Setup());}catch(Exception e){MessageBox.Show(e.Message,"安装自律");}
 }
}