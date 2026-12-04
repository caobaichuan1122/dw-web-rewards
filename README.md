# Dark War 官网免费奖励脚本

需要：Windows、Microsoft Edge、Python 3.10+、`websockets` 11 以上。

## 安装

不想装 Python 的，从本仓库的 Releases 下载 `DWRewards-portable.zip`，解压后双击 `DWRewards.exe`。

用源码运行的，装好 Python 后在本目录执行：

```powershell
python -m pip install -r requirements.txt
```

## 窗口界面

运行 `pythonw gui.py`。可以添加账号、重新扫码、删除、领取，以及开关每天自动领取。

## 命令行

在本目录运行：

| 命令 | 作用 |
|---|---|
| `python dw_rewards.py add 大号` | 添加账号，弹出二维码后用游戏扫码 |
| `python dw_rewards.py login 大号` | 登录失效后重新扫码 |
| `python dw_rewards.py run` | 所有账号依次领取 |
| `python dw_rewards.py run 大号` | 只领一个账号 |
| `python dw_rewards.py list` | 查看账号 |
| `python dw_rewards.py remove 大号` | 删除账号和它的登录数据 |

每天自动运行（默认 13:15）和取消：

```powershell
python dw_rewards.py schedule 13:15
```

```powershell
python dw_rewards.py unschedule
```

- 登录失效时弹窗提醒，点"是"直接扫码，扫完接着领。弹窗 1 小时没人点就自动关闭。
- 只领免费项：签到、免费通行证、三个访问类日常任务、已达成的周常和成就、会员中心免费礼包。
- 邀请活动页不处理。
- 日志在 `logs\`。
- `profiles\` 里是登录状态，等同于账号凭证，不要发给别人，不要提交到 git。

## 打包绿色版

在本目录依次运行，成品是 `dist\DWRewards-portable.zip`：

```powershell
python -m venv .venv-build
```

```powershell
.venv-build\Scripts\python.exe -m pip install pyinstaller -r requirements.txt
```

```powershell
.venv-build\Scripts\python.exe build.py
```

zip 传到 GitHub Releases，不要提交进仓库。
