"""切片 → 串行调用 qwen3-asr-flash → 拼接去重 → 句级时间码。

用法：
    python transcribe.py <工作目录> [--chunk 240] [--overlap 4]

工作目录里需要有 audio.m4a（fetch_episode.py --download 生成）。
可中断重跑：已转写的切片会跳过。

环境变量：
    DASHSCOPE_API_KEY  必填，阿里云百炼 / MaaS 的 API key
    ASR_BASE_URL       可选，OpenAI 兼容地址，默认 https://dashscope.aliyuncs.com/compatible-mode/v1
    ASR_MODEL          可选，默认 qwen3-asr-flash

输出（写入工作目录）：
    asr/NNN.mp3, asr/NNN.txt  切片音频与单片转写（首行 @@OFFSET <start> <end>）
    full_clean.txt            拼接去重后的连续全文
    sentences.json            [{"seconds": 起始秒, "text": 句子}]，时间码为切片内按字数线性插值
"""
import argparse
import base64
import difflib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

BASE_URL = os.environ.get("ASR_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1").rstrip("/")
MODEL = os.environ.get("ASR_MODEL", "qwen3-asr-flash")
KEY = os.environ.get("DASHSCOPE_API_KEY", "")
SEARCH_CHARS = 120    # 在 cur 末尾、nxt 开头各取多少字找重叠
EDGE_CHARS = 50       # 锚点距 cur 末尾、nxt 开头的最大距离
MIN_ANCHOR_CHARS = 5  # 锚点最少字数
MAX_GAP = 4           # 相邻公共片段之间允许的差异字数
SENTENCE_END = re.compile(r"(?<=[。！？!?；;])")


def probe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", path],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return float(out)


def cut(src, dst, start, length):
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start:.2f}", "-t", f"{length:.2f}", "-i", src,
         "-ar", "16000", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "32k", dst],
        check=True,
    )


def asr(mp3_path, retries=5):
    b64 = base64.b64encode(open(mp3_path, "rb").read()).decode()
    body = json.dumps({
        "model": MODEL,
        "messages": [{"role": "user", "content": [{
            "type": "input_audio",
            "input_audio": {"data": "data:audio/mp3;base64," + b64, "format": "mp3"},
        }]}],
    }).encode()
    req = urllib.request.Request(
        BASE_URL + "/chat/completions", data=body,
        headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json"},
    )
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                content = json.load(r)["choices"][0]["message"]["content"]
            if isinstance(content, list):
                content = "".join(part.get("text", "") for part in content)
            return content.strip()
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            # 限流有时返回 400 而非 429，所以 400 也重试；鉴权错误直接退出
            if e.code in (401, 403):
                sys.exit(f"鉴权失败（HTTP {e.code}）：检查 DASHSCOPE_API_KEY 和 ASR_BASE_URL 是否匹配。{detail}")
            if attempt == retries:
                raise RuntimeError(f"HTTP {e.code}：{detail}") from e
            print(f"  HTTP {e.code}，{attempt * 10} 秒后重试：{detail}")
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == retries:
                raise
            print(f"  网络错误 {e}，{attempt * 10} 秒后重试")
        time.sleep(attempt * 10)


def find_splice(cur, nxt):
    """在 cur 结尾和 nxt 开头之间找重叠，返回 (cur 保留到的位置, nxt 开始的位置)，没找到返回 None。

    两片对同一段音频的识别结果在标点、语气词上常有差异，cur 结尾还会被切片边界截断，
    所以不能假设重叠段等长。先找最长公共片段作锚点，再沿后续相邻的公共片段推进，
    在最后一个对齐的字处接上 nxt。
    """
    a, b = cur[-SEARCH_CHARS:], nxt[:SEARCH_CHARS]
    blocks = [m for m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() if m.size >= 2]
    if not blocks:
        return None
    k = max(range(len(blocks)), key=lambda j: blocks[j].size)
    anchor = blocks[k]
    # 锚点必须落在 cur 尾部、nxt 头部，否则是偶然重复的词
    if anchor.size < MIN_ANCHOR_CHARS or anchor.a + anchor.size < len(a) - EDGE_CHARS or anchor.b > EDGE_CHARS:
        return None
    last = anchor
    for m in blocks[k + 1:]:
        if m.a - (last.a + last.size) > MAX_GAP or m.b - (last.b + last.size) > MAX_GAP:
            break
        last = m
    return len(cur) - len(a) + last.a + last.size, last.b + last.size


def stitch(parts):
    """拼接切片，同时为每个字记录插值时间。"""
    text, times = "", []
    for i, p in enumerate(parts):
        t = p["text"]
        span = p["end"] - p["start"]
        char_times = [p["start"] + span * k / max(len(t), 1) for k in range(len(t))]
        cut = find_splice(text, t) if i else (0, 0)
        if cut is None:
            print(f"  警告：第 {i:03d} 片与上一片没找到重叠，直接相接，接缝处可能有重复或遗漏，需人工核对")
            cut = (len(text), 0)
        text = text[:cut[0]] + t[cut[1]:]
        times = times[:cut[0]] + char_times[cut[1]:]
    return text, times


def split_sentences(text, times):
    sentences, pos = [], 0
    for piece in SENTENCE_END.split(text):
        stripped = piece.strip()
        if stripped:
            lead = len(piece) - len(piece.lstrip())
            sentences.append({"seconds": round(times[pos + lead], 1), "text": stripped})
        pos += len(piece)
    return sentences


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("work")
    ap.add_argument("--chunk", type=float, default=240, help="切片秒数，单次请求上限约 5 分钟")
    ap.add_argument("--overlap", type=float, default=4, help="相邻切片重叠秒数")
    args = ap.parse_args()

    if not KEY:
        sys.exit("未设置 DASHSCOPE_API_KEY，无法调用 qwen3-asr-flash。")
    src = os.path.join(args.work, "audio.m4a")
    if not os.path.exists(src):
        sys.exit(f"找不到 {src}，先运行 fetch_episode.py --download。")
    chunk_dir = os.path.join(args.work, "asr")
    os.makedirs(chunk_dir, exist_ok=True)

    dur = probe_duration(src)
    n = int(dur // args.chunk) + (1 if dur % args.chunk else 0)
    # 尾巴太短时并入上一片，避免出现一个几乎全是重叠部分的切片
    if n > 1 and dur - (n - 1) * args.chunk < 10:
        n -= 1
    print(f"音频 {dur:.1f} 秒，切 {n} 片，串行转写（并发会触发限流）")

    parts = []
    for i in range(n):
        start = max(0.0, i * args.chunk - (args.overlap if i else 0))
        end = dur if i == n - 1 else (i + 1) * args.chunk
        mp3 = os.path.join(chunk_dir, f"{i:03d}.mp3")
        txt = os.path.join(chunk_dir, f"{i:03d}.txt")
        if not (os.path.exists(txt) and os.path.getsize(txt) > 0):
            if not os.path.exists(mp3):
                cut(src, mp3, start, end - start)
            t0 = time.time()
            result = asr(mp3)
            with open(txt, "w", encoding="utf-8") as f:
                f.write(f"@@OFFSET {start:.2f} {end:.2f}\n{result}")
            print(f"[{i + 1}/{n}] {start:.0f}-{end:.0f}s 完成，{time.time() - t0:.1f} 秒，{len(result)} 字")
        s = open(txt, encoding="utf-8").read()
        m = re.match(r"@@OFFSET ([\d.]+) ([\d.]+)\n", s)
        parts.append({"start": float(m.group(1)), "end": float(m.group(2)), "text": s[m.end():].strip()})

    text, times = stitch(parts)
    with open(os.path.join(args.work, "full_clean.txt"), "w", encoding="utf-8") as f:
        f.write(text)
    sentences = split_sentences(text, times)
    with open(os.path.join(args.work, "sentences.json"), "w", encoding="utf-8") as f:
        json.dump(sentences, f, ensure_ascii=False, indent=1)
    print(f"全文 {len(text)} 字，{len(sentences)} 句 → full_clean.txt, sentences.json")


if __name__ == "__main__":
    main()
