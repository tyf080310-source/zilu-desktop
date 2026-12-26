using System;
using System.Windows.Automation;
using System.Runtime.InteropServices;
using System.Linq;
class Domain {
 [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
 static string Read(IntPtr h) {
   var w=AutomationElement.FromHandle(h);
   var c=new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.Edit);
   var tree=TreeWalker.ControlViewWalker;
   var q=new System.Collections.Generic.Queue<AutomationElement>();
   q.Enqueue(w);
   for(int i=0;q.Count>0 && i<220;i++){
     var el=q.Dequeue();
     var type=el.Current.ControlType;
     if(type==ControlType.Document || type==ControlType.List || type==ControlType.TabItem) continue;
     if(type==ControlType.Edit && !el.Current.IsOffscreen){
       var id=el.Current.AutomationId;
       var name=el.Current.Name.ToLowerInvariant();
       if(id=="addressEditBox" || id=="urlbar-input" || name.Contains("地址栏") || name.Contains("地址和搜索") || name.Contains("address and search") || name.Contains("address bar") || name.Contains("搜索或输入网址")){
         var val=((ValuePattern)el.GetCurrentPattern(ValuePattern.Pattern)).Current.Value.Trim();
         Uri uri;
         if(!val.Contains("://")) val="https://"+val;
         if(Uri.TryCreate(val,UriKind.Absolute,out uri) && (uri.Scheme=="https"||uri.Scheme=="http")) return uri.IdnHost;
         return "-";
       }
     }
     var child=tree.GetFirstChild(el);
     while(child!=null && q.Count<260){q.Enqueue(child);child=tree.GetNextSibling(child);}
   }
   return "?";
 }
 [MTAThread] static void Main(){
   string s;
   while((s=Console.ReadLine())!=null){
    try{var h=new IntPtr(long.Parse(s));Console.WriteLine(Read(h));}
    catch{Console.WriteLine("?");}
   }
 }
}
