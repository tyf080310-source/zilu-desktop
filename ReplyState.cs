using System;
using System.Windows.Automation;
using System.Text.RegularExpressions;
class Detect {static bool argsDebug=false;
 [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
 // Only numerical layout/text-size signals leave this process.
 static readonly Regex clock = new Regex(@"^(?:(?:已)?(?:思考|用时|耗时|生成中|思考中|运行中|正在思考|thinking|working|elapsed|generating|thought for)\s*)?(?:\d+[:：]\d+(?::\d+)?|\d+(?:[.,]\d+)?\s*(?:秒|分钟|分|秒钟|s|sec|seconds?|m|min|minutes?))(?:\s*\d+\s*(?:秒|s))?[.… ]*$",RegexOptions.IgnoreCase);
 static long OutputMetric(AutomationElement root){
  try{
   var req=new CacheRequest();
   req.Add(AutomationElement.NameProperty);
   req.Add(AutomationElement.BoundingRectangleProperty);
   var types=new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.Text);
   var box=root.Current.BoundingRectangle;
   long total=0, tail=0;
   int count=0;
   using(req.Activate()){
    foreach(AutomationElement e in root.FindAll(TreeScope.Descendants,types)){
     var rect=e.Cached.BoundingRectangle;
     // Exclude the left navigation rail and small status decorations.
     if(!rect.IsEmpty && !box.IsEmpty && rect.Right<box.Left+Math.Min(box.Width*.19,240))continue;
     var value=(e.Cached.Name??"").Trim();
     if(value.Length==0 || (value.Length<64 && clock.IsMatch(value)))continue;
     count++;
     total+=value.Length;
     tail=((tail<<6)+(value.Length%64))&0xffffff;
    }
   }
   if(count==0)return -1;
   return (total<<24)+tail;
  }catch{return -1;}
 }
 static string Get(IntPtr h){
 var root=AutomationElement.FromHandle(h);
 var condition=new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.Button);
 var req=new CacheRequest();
 req.Add(AutomationElement.BoundingRectangleProperty);req.Add(AutomationElement.NameProperty);req.Add(AutomationElement.AutomationIdProperty);req.Add(AutomationElement.IsOffscreenProperty);
 var box=root.Current.BoundingRectangle;double stopY=-1,sendY=-1;bool ready=false,busy=false,failed=false;int n=0;
 using(req.Activate()){
 foreach(AutomationElement b in root.FindAll(TreeScope.Descendants,condition)){
 var nm=(b.Cached.Name??"").Trim().ToLowerInvariant();var id=(b.Cached.AutomationId??"").ToLowerInvariant();
 if(b.Cached.IsOffscreen && !IsIconic(h))continue;
 n++;var rect=b.Cached.BoundingRectangle;var y=box.Height>0?(rect.Top-box.Top)/box.Height:0;
 if(Regex.IsMatch(nm,@"^(停止|停止生成|停止响应|停止回复|停止回答|停止输出|停止流式传输|停止任务|停止运行|中止生成|中止任务|取消生成|终止任务|stop|stop generating|stop generation|stop response|stop streaming|stop turn|stop task|interrupt|interrupt turn|abort generation|cancel generation)(\s*[(（].*|\s+esc)?$")||id=="stop-button"){busy=true;stopY=Math.Max(stopY,y);}
 if(Regex.IsMatch(nm,@"^(发送|提交|发送消息|发送提示|发送提示词|语音模式|听写|开启语音模式|使用语音模式|send|send message|send prompt|submit|dictate|start voice mode|use voice mode)(\s*[(（].*)?$")||id=="send-button"){ready=true;if(nm!="听写" && nm!="dictate")sendY=Math.Max(sendY,y);}
 if(Regex.IsMatch(nm,@"^(重试连接|重新连接|reconnect|retry connection)$"))failed=true;
 }}
 if(!IsIconic(h) && busy && ready && stopY>=0 && (stopY<0.48 || sendY>stopY+0.08))busy=false; if(argsDebug)Console.Error.WriteLine("stop="+stopY+" send="+sendY); return (busy?"busy":failed?"error":ready?"ready":"unknown")+" "+((busy||argsDebug)?OutputMetric(root):-1);
 }
 static void Main(string[] args){try{argsDebug=args.Length>1;Console.WriteLine(Get(new IntPtr(long.Parse(args[0]))));}catch{Console.WriteLine("unknown -1");}}
}

