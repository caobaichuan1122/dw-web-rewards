# Dark War Web Store Free Reward Claimer

English | [中文](README.zh-CN.md)

Claims the free rewards on the Dark War: Survival web payment page. Supports several accounts, each signed in by scanning a QR code with the game. Edge runs invisibly in the background and the QR code is shown in a small window of the tool's own.

Requires Windows 10/11 and Microsoft Edge. The user interface is in Chinese.

## What it claims

- 7-day check-in and the free column of the Value Pass
- The three page-visit daily tasks, plus completed weekly tasks and achievements
- Free packs in the Member Center

It never presses purchase tasks or buttons that show a price. The invite event page is not handled.

## Portable version (no Python needed)

1. Download `DWRewards-portable.zip` from this repository's Releases and unzip it into a permanent folder.
2. Double-click `DWRewards.exe`. If Windows says it protected your PC, click "More info", then "Run anyway".
3. Click **添加账号** (Add account), enter a nickname for it, and scan the QR code with the game.
4. Click **全部领取** (Claim all). To claim every day, tick **每天自动领取** (Claim daily, 13:15 by default).

Other buttons: **重新扫码** (sign in again), **删除** (remove account), **领取选中** (claim the selected account).

## Running from source

Requires Python 3.10+. In this folder:

```powershell
python -m pip install -r requirements.txt
```

```powershell
pythonw gui.py
```

## Command line

| Command | What it does |
|---|---|
| `python dw_rewards.py add main` | Add an account and scan the QR code |
| `python dw_rewards.py login main` | Sign in again after the session expires |
| `python dw_rewards.py run` | Claim for every account |
| `python dw_rewards.py run main` | Claim for one account |
| `python dw_rewards.py list` | List accounts |
| `python dw_rewards.py remove main` | Remove an account and its login data |
| `python dw_rewards.py schedule 13:15` | Run every day at the given time |
| `python dw_rewards.py unschedule` | Stop the daily run |

## Notes

- When a login expires, a prompt appears. Choose "Yes" to scan again and claiming continues. The prompt closes itself after one hour.
- Logs are in `logs\`.
- `profiles\` holds your signed-in sessions. Treat it like a password: never share or commit it.
- If you move the folder after enabling the daily run, untick it and tick it again.

## Building the portable version

Run these in this folder. The result is `dist\DWRewards-portable.zip`.

```powershell
python -m venv .venv-build
```

```powershell
.venv-build\Scripts\python.exe -m pip install pyinstaller -r requirements.txt
```

```powershell
.venv-build\Scripts\python.exe build.py
```

Upload the zip to GitHub Releases; do not commit it.

## Disclaimer

This tool is not affiliated with the game or its publisher. The website may not allow automation, and you use it at your own risk.
