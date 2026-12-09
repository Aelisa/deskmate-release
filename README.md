# DeskMate 桌面小黄条

Windows 桌面小组件：日历（法定节假日与调休标识）、待办、便签、时钟天气。

本仓库只做**发行与下载**，源码不在此公开。

## 下载

- 安装包（推荐）：[最新版本 Releases](https://github.com/Aelisa/deskmate-release/releases/latest)
  下载 `DeskMate-Setup.exe`
- 免安装便携版：同一 Release 里的 `DeskMate-Portable.exe`，双击即用
- 校验值：同一 Release 里的 `SHA256SUMS.txt`

国内访问更稳的镜像：<https://gitee.com/LZTZT/deskmate-release/releases>

### 校验

PowerShell：

```powershell
Get-FileHash .\DeskMate-Setup.exe -Algorithm SHA256
```

与 `SHA256SUMS.txt` 对应行比对，一致后再运行。

## 说明

- exe 未做代码签名，SmartScreen / Defender / 第三方杀软可能提示「未知发布者」，属常见误报；
  请先核对 SHA256 与来源，再决定是否继续。
- 安装包默认装到当前用户目录，不弹 UAC；程序数据在 `%APPDATA%\DeskMate`，与安装目录解耦，
  升级不丢数据。
- 命令行支持 `--import <json>` 导入待办/便签/日程、`--export <path>` 只读导出快照、
  `--version` 查看版本。

## 技能（可选）

装好程序后，AI 可以把会议记录、任务清单、带时间段的表格直接写进小黄条。技能**不含程序源码**，
只调用本机已安装的程序，数据写入 `%APPDATA%\DeskMate`。

### Claude Code

本仓库根目录同时是 Claude Code 插件市场，两种装法任选：

```text
# 1) UI 安装（推荐）
/plugin marketplace add Aelisa/deskmate-release                              # GitHub
/plugin marketplace add https://gitee.com/LZTZT/deskmate-release.git        # Gitee
/plugin install deskmate-todo@deskmate

# 2) 手动安装
下载根目录的 deskmate-todo-claude.zip，解压后把 deskmate-todo 文件夹放进 ~/.claude/skills/
```

### WorkBuddy

在 WorkBuddy 市场安装免费技能 `deskmate-todo`（DeskMate 待办助手）即可；市场里暂时没搜到时，
下载 `deskmate-todo.zip` 解压到 `%USERPROFILE%\.workbuddy\skills\`，重启客户端。

## 许可

MIT，见 [LICENSE](LICENSE)。Copyright (c) 2026 帝一
