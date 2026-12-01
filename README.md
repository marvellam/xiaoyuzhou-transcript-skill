# xiaoyuzhou-transcript

一个 Claude Code skill：给它一个小宇宙单集链接，它会转写整期音频，生成四份 Markdown 文件：

| 文件 | 内容 |
|---|---|
| `01-逐字稿-原始.md` | 未改字的 ASR 原文，每句带时间码，文末列疑点 |
| `02-逐字稿-可读整理稿.md` | 按章节分节、标注说话人的可读版 |
| `03-节目信息与来源.md` | 节目元数据、shownotes 全文、转写方法记录 |
| `04-总结.md` | 内容概述、章节推进表、可引用的判断、事实核验提醒 |

转写用阿里云百炼的 `qwen3-asr-flash`。一小时的节目大约 2 分钟转完。

## 安装

需要 [Claude Code](https://claude.com/claude-code)、Python 3.9+ 和 [ffmpeg](https://ffmpeg.org/download.html)。脚本只用 Python 标准库，不用 `pip install`。

把 `xiaoyuzhou-transcript/` 目录复制到 Claude Code 的 skills 目录：

```bash
git clone https://github.com/marvellam/xiaoyuzhou-transcript-skill.git
```

```bash
cp -r xiaoyuzhou-transcript-skill/xiaoyuzhou-transcript ~/.claude/skills/
```

Windows 上复制到 `%USERPROFILE%\.claude\skills\`。只想在某个项目里用，就复制到项目的 `.claude/skills/`。

## 配置 API key

到 [阿里云百炼控制台](https://bailian.console.aliyun.com/) 开通服务并创建 API key，然后设成环境变量 `DASHSCOPE_API_KEY`。

Windows（设置后重开终端和 Claude Code）：

```bash
setx DASHSCOPE_API_KEY "sk-你的key"
```

macOS / Linux（写进 `~/.zshrc` 或 `~/.bashrc`）：

```bash
export DASHSCOPE_API_KEY="sk-你的key"
```

可选变量：

- `ASR_BASE_URL`：默认是北京区域 `https://dashscope.aliyuncs.com/compatible-mode/v1`。用新加坡区域的 key 时改成 `https://dashscope-intl.aliyuncs.com/compatible-mode/v1`。美国区域不支持。
- `ASR_MODEL`：默认 `qwen3-asr-flash`。

不要把 key 写进代码或提交到仓库。

## 使用

在 Claude Code 里直接说：

```text
帮我转写这期小宇宙：https://www.xiaoyuzhoufm.com/episode/xxxxxxxx
```

Claude 会抓取节目信息、下载音频、转写、校准时间码，然后生成四份文件。默认放在当前目录的 `transcripts/` 下；如果项目的 CLAUDE.md 规定了素材存放位置，会按规定放。

脚本也可以单独运行，见 [SKILL.md](xiaoyuzhou-transcript/SKILL.md)。

## 已知限制

- 说话人是根据上下文推断的，可能标错。
- 时间码由插值和官方章节时间码校准得到，误差约 ±30 秒，只适合定位。
- ASR 会在人名、书名、外语词上出错。原始稿不改字，疑点列在文末，需要人工核对。
- 付费和私有单集不处理。
- 依赖小宇宙网页结构，网页改版后抓取可能失效。

## 版权

本工具只用于个人学习、研究和内部参考。节目内容的版权属于原节目及其创作者。用本工具生成的转写稿不要公开发布或二次分发。

代码以 [MIT 许可证](LICENSE) 发布。
