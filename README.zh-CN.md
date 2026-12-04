# Dark War 官网免费奖励领取工具

[English](README.md) | 中文

自动领取 Dark War: Survival 官网支付页的免费奖励，支持多账号，游戏扫码登录。Edge 只在后台运行，登录二维码显示在工具自己的小窗口里。

需要：Windows 10/11 和 Microsoft Edge。

## 领哪些

- 七日签到、通行证免费档
- 三个访问类日常任务、已达成的周常和成就
- 会员中心免费礼包

充值任务和带价格的按钮不会点。邀请活动页不处理。

## 绿色版（不用装 Python）

1. 从本仓库的 Releases 下载 `DWRewards-portable.zip`，解压到一个固定的文件夹。
2. 双击 `DWRewards.exe`。如提示"已保护你的电脑"，点"更多信息"再点"仍要运行"。
3. 点"添加账号"，起个别名，用游戏扫描二维码。
4. 点"全部领取"。要每天自动领就勾上"每天自动领取"（默认 13:15）。

## 用源码运行

需要 Python 3.10+。在本目录执行：

```powershell
python -m pip install -r requirements.txt
```

```powershell
pythonw gui.py
```

## 命令行

| 命令 | 作用 |
|---|---|
| `python dw_rewards.py add 大号` | 添加账号，弹出二维码后用游戏扫码 |
| `python dw_rewards.py login 大号` | 登录失效后重新扫码 |
| `python dw_rewards.py run` | 所有账号依次领取 |
| `python dw_rewards.py run 大号` | 只领一个账号 |
| `python dw_rewards.py list` | 查看账号 |
| `python dw_rewards.py remove 大号` | 删除账号和它的登录数据 |
| `python dw_rewards.py schedule 13:15` | 每天定时运行 |
| `python dw_rewards.py unschedule` | 取消定时运行 |

## 说明

- 登录失效时弹窗提醒，点"是"直接扫码，扫完接着领。弹窗 1 小时没人点会自动关闭。
- 日志在 `logs\`。
- `profiles\` 里是登录状态，等同于账号凭证，不要发给别人，不要提交到 git。
- 开了每天自动领取后如果移动了文件夹，要取消勾选再重新勾一次。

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

## 免责声明

本工具与游戏官方无关。网站可能不允许自动操作，使用造成的账号风险自负。
