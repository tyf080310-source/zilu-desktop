# 自律 v1.3.6 构建说明

主程序使用 64 位 Python 3.12、pywebview 和系统自带或单独安装的 Edge WebView2。安装器使用 Windows 的 .NET Framework 4.x C# 编译器。所有构建输入均在仓库中。请在单独克隆的工作区根目录使用 PowerShell，构建输出放在独立目录，保留之前的发布文件。

~~~powershell
py -3.12 -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r .\packaging\requirements-build.txt
& $py -X utf8 .\packaging\package.py --out ..\zilu-build
~~~

输出在 `..\zilu-build\dist`。安装包编译后会检查内嵌程序、卸载器和图标，并生成 SHA256.txt。`umbrella.ico` 已包含 16 个尺寸。修改 `ui/umbrella.svg` 后，可用安装了 Edge、Node.js 和 playwright-core 的构建环境运行 `node packaging/icon.cjs ..\umbrella.png` 重新生成 ICO。

## 验证

开发阶段可运行下列命令。界面测试使用 Edge 无头浏览器，要求 Node.js 能找到 playwright-core。`test_native_topmost.py` 在隔离桌面模拟窗口响应延迟，检查专注桌面能否还原窗口原有的置顶状态。`test_native_bilibili.py` 在隔离桌面模拟哔哩哔哩客户端打开独立播放器，检查播放器的显示和底栏标签。`test_native_popup.py` 在隔离桌面检查独立弹窗的遮挡和必要操作窗口的显示。最后一项测试只在没有已运行的自律 EXE 时运行，它会创建独立的 Windows 桌面和临时配置，用随机测试密码验证退出流程。无系统托盘的测试桌面会跳过托盘恢复场景。

~~~powershell
& $py -I -X utf8 .\tests\test_focus_desktop.py
& $py -I -X utf8 .\tests\test_layout_session.py
& $py -I -X utf8 .\tests\test_native_layout.py
& $py -I -X utf8 .\tests\test_system_status.py
& $py -I -X utf8 .\tests\test_native_shelf.py
& $py -I -X utf8 .\tests\test_native_topmost.py
& $py -I -X utf8 .\tests\test_native_bilibili.py
& $py -I -X utf8 .\tests\test_native_popup.py
& $py -I -X utf8 .\tests\test_popup_guard.py
node .\tests\test_focus_ui.cjs
node .\tests\test_shelf_lock.cjs
node .\tests\test_workspace.cjs
& $py -I -X utf8 .\packaging\check_exe.py ..\zilu-build\dist\自律.exe
~~~

## 运行路径

- EXE 使用 `%LOCALAPPDATA%\ZiluDesktop\data`。开发模式使用本地 `data`，两者互相独立。不要打包开发目录里的配置。
- 应用内标识使用同一份 SVG。Windows 的 EXE、安装器、托盘、窗口和快捷方式使用同一图标。快捷方式引用安装位置下 `自律.exe,0`。
- 正常最小化保留任务栏按钮。只有显式 --tray 启动且托盘就绪才会隐藏窗口。正常退出时由主窗口的 closing 事件调用密码验证，覆盖窗口关闭、Alt+F4 与托盘的退出选项。不要用强制结束进程的方式测试正常退出。
- 后续发布需更新 `packaging` 里的 C# 和版本资源、使用说明以及 `desktop.py` 中的版本号，单独提交和标记新版本。
