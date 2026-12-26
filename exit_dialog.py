"""Password prompt for normal Windows close requests, including tray exit."""
from __future__ import annotations


class ExitGuard:
    """pywebview's synchronous closing event cancels the close on False."""

    def __init__(self, window, api):
        self.window = window
        self.api = api
        self.prompting = False

    def check(self):
        if self.prompting:
            return False
        if 'pwd' not in self.api.cfg:
            return True
        self.prompting = True
        try:
            return self._prompt() is True
        except Exception:
            # pywebview ignores exceptions from callbacks. Never let a failed
            # password dialog be interpreted as permission to shut down.
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, '未能打开密码验证，请稍后重试。', '自律', 16)
            return False
        finally:
            self.prompting = False

    def _prompt(self, focus_action=None):
        # Called on the Windows Forms thread. Avoid synchronous JavaScript
        # evaluation here because closing blocks the WebView2 message loop.
        from System.Drawing import Color, Font, FontStyle, Size
        import System.Windows.Forms as forms

        owner = self.window.native
        protected = 'pwd' in self.api.cfg
        if not owner.Visible:
            owner.Show()
        if owner.WindowState == forms.FormWindowState.Minimized:
            owner.WindowState = forms.FormWindowState.Normal
        owner.Activate()
        dialog = forms.Form()
        try:
            scale = max(1, owner.DeviceDpi / 96.0) if hasattr(owner, 'DeviceDpi') else 1
            def px(x):
                return int(round(x * scale))
            dark = self.api.cfg.get('theme') == 'dark'
            fg = Color.FromArgb(240, 239, 234) if dark else Color.FromArgb(37, 37, 34)
            bg = Color.FromArgb(33, 34, 31) if dark else Color.FromArgb(248, 247, 243)
            dialog.Text = '结束专注' if focus_action else '退出自律'
            dialog.FormBorderStyle = forms.FormBorderStyle.FixedDialog
            dialog.MaximizeBox = False
            dialog.MinimizeBox = False
            dialog.ShowInTaskbar = False
            dialog.StartPosition = forms.FormStartPosition.CenterParent
            dialog.TopMost = bool(self.api._curtain.is_open)
            dialog.Icon = owner.Icon
            dialog.Font = Font('Microsoft YaHei UI', 10.0)
            dialog.ForeColor, dialog.BackColor = fg, bg
            dialog.ClientSize = Size(px(374), px(201))

            def add(control, text, x, y, width, height):
                control.Text = text
                control.SetBounds(px(x), px(y), px(width), px(height))
                dialog.Controls.Add(control)
                return control

            heading = focus_action if focus_action else '输入密码以退出自律'
            label = add(forms.Label(), heading, 22, 19, 330, 29)
            label.Font = Font('Microsoft YaHei UI', 12.0, FontStyle.Bold)
            field = add(forms.TextBox(), '', 24, 62, 326, 32)
            field.AccessibleName = '专注密码' if focus_action else '退出密码'
            field.Visible = protected
            field.UseSystemPasswordChar = True
            field.Font = Font('Microsoft YaHei UI', 12.0)
            field.BackColor = Color.FromArgb(49,50,47) if dark else Color.White
            field.ForeColor = fg
            if not protected:
                add(forms.Label(), '确定要提前结束专注并返回桌面吗？', 24, 65, 326, 50)
            failure = add(forms.Label(), '请输入密码' if protected and focus_action else '', 22, 100, 330, 32)
            failure.ForeColor = Color.FromArgb(241,152,130) if dark else Color.FromArgb(168,70,47)
            cancel = add(forms.Button(), '取消', 166, 143, 86, 36)
            submit = add(forms.Button(), '结束' if focus_action else '退出', 264, 143, 86, 36)
            for button in (cancel, submit):
                button.FlatStyle = forms.FlatStyle.Flat
                button.FlatAppearance.BorderSize = 1
                button.FlatAppearance.BorderColor = Color.FromArgb(138,113,80)
                button.UseVisualStyleBackColor = False
            cancel.ForeColor, cancel.BackColor = fg, bg
            submit.ForeColor, submit.BackColor = bg, fg
            submit.FlatAppearance.BorderColor = fg
            cancel.DialogResult = forms.DialogResult.Cancel
            dialog.AcceptButton = submit if protected else cancel
            dialog.CancelButton = cancel
            dialog.ActiveControl = field if protected else cancel
            approved = False

            def verify(sender, event):
                nonlocal approved
                if 'pwd' in self.api.cfg and (not field.Text or not self.api._verify_pwd(field.Text)):
                    failure.Text = '密码不正确，请重新输入'
                    field.Clear()
                    field.Focus()
                    return
                approved = True
                dialog.DialogResult = forms.DialogResult.OK

            submit.Click += verify
            result = dialog.ShowDialog(owner)
            return approved and result == forms.DialogResult.OK
        finally:
            dialog.Dispose()


def confirm_focus_end(window, api, action):
    """Show one native, owned dialog. A bridge thread must not create WinForms."""
    from System import Boolean, Func
    owner = window.native
    def ask():
        if owner.IsDisposed or owner.Disposing:
            return False
        return ExitGuard(window, api)._prompt(action)
    if owner.InvokeRequired:
        return bool(owner.Invoke(Func[Boolean](ask)))
    return ask()
