"""抓取小宇宙单集页元数据，解析 shownotes 和章节时间码，可选下载音频。

用法：
    python fetch_episode.py <单集链接> [--work 目录] [--download]

输出（写入工作目录）：
    episode.json   节目元数据 + 章节锚点
    shownotes.txt  shownotes 纯文本
    audio.m4a      音频（加 --download 时）
"""
import argparse
import html
import json
import os
import re
import sys
import tempfile
import urllib.request
from html.parser import HTMLParser

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
BLOCK_TAGS = {"p", "br", "li", "div", "figure", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "tr"}
TIMECODE = re.compile(
    r"^\s*[\(（\[【]?\s*((?:\d{1,2}:)?\d{1,2}:\d{2})\s*[\)）\]】]?\s*[|｜:：\-—–·]*\s*(.*)$"
)


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in BLOCK_TAGS:
            self.parts.append("\n")
        if tag == "li":
            self.parts.append("- ")

    def handle_endtag(self, tag):
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)

    def text(self):
        raw = html.unescape("".join(self.parts))
        lines = [ln.strip() for ln in raw.splitlines()]
        out, blank = [], False
        for ln in lines:
            if ln:
                out.append(ln)
                blank = False
            elif not blank and out:
                out.append("")
                blank = True
        return "\n".join(out).strip()


def html_to_text(s):
    p = _TextExtractor()
    p.feed(s or "")
    return p.text()


def to_seconds(tc):
    secs = 0
    for part in tc.split(":"):
        secs = secs * 60 + int(part)
    return secs


def parse_chapters(text):
    chapters = []
    for line in text.splitlines():
        m = TIMECODE.match(line.lstrip("- "))
        if m and m.group(2).strip():
            chapters.append({"time": m.group(1), "seconds": to_seconds(m.group(1)), "title": m.group(2).strip()})
    # 只保留单调递增的序列，过滤 shownotes 里偶然出现的时间字样
    result = []
    for c in chapters:
        if not result or c["seconds"] > result[-1]["seconds"]:
            result.append(c)
    return result


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8")


def extract_episode(page):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    if not m:
        sys.exit("页面中没有找到 __NEXT_DATA__，小宇宙可能改版了，或链接不是单集页。")
    data = json.loads(m.group(1))
    ep = data.get("props", {}).get("pageProps", {}).get("episode")
    if not ep:
        sys.exit("__NEXT_DATA__ 中没有 episode 字段，确认链接是 xiaoyuzhoufm.com/episode/<id>。")
    return ep


def download(url, path):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    tmp = path + ".part"
    with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            buf = r.read(1 << 20)
            if not buf:
                break
            f.write(buf)
            done += len(buf)
            if total and sys.stdout.isatty():
                print(f"\r下载 {done / 1e6:.1f}/{total / 1e6:.1f} MB", end="", flush=True)
    print(f"\r下载完成 {done / 1e6:.1f} MB")
    os.replace(tmp, path)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--work", help="工作目录，默认 <系统临时目录>/xiaoyuzhou/<单集ID>")
    ap.add_argument("--download", action="store_true", help="同时下载音频")
    args = ap.parse_args()

    m = re.search(r"xiaoyuzhoufm\.com/episode/([0-9a-zA-Z]+)", args.url)
    if not m:
        sys.exit("链接格式应为 https://www.xiaoyuzhoufm.com/episode/<id>")
    eid = m.group(1)
    work = args.work or os.path.join(tempfile.gettempdir(), "xiaoyuzhou", eid)
    os.makedirs(work, exist_ok=True)

    ep = extract_episode(fetch(f"https://www.xiaoyuzhoufm.com/episode/{eid}"))
    pod = ep.get("podcast", {})
    shownotes = html_to_text(ep.get("shownotes") or ep.get("description") or "")
    info = {
        "eid": eid,
        "url": f"https://www.xiaoyuzhoufm.com/episode/{eid}",
        "title": ep.get("title"),
        "podcast": pod.get("title"),
        "author": pod.get("author"),
        "podcasters": [p.get("nickname") for p in pod.get("podcasters", [])],
        "pubDate": ep.get("pubDate"),
        "duration": ep.get("duration"),
        "audio_url": (ep.get("enclosure") or {}).get("url"),
        "payType": ep.get("payType"),
        "isPrivateMedia": ep.get("isPrivateMedia"),
        "playCount": ep.get("playCount"),
        "permissions": {p.get("name"): p.get("status") for p in ep.get("permissions", [])},
        "chapters": parse_chapters(shownotes),
    }
    with open(os.path.join(work, "episode.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=2)
    with open(os.path.join(work, "shownotes.txt"), "w", encoding="utf-8") as f:
        f.write(shownotes)

    print(f"工作目录：{work}")
    print(f"节目：{info['podcast']}｜{info['title']}")
    print(f"时长：{info['duration']} 秒｜章节锚点：{len(info['chapters'])} 个")
    if info["payType"] != "FREE" or info["isPrivateMedia"] or not info["audio_url"]:
        sys.exit("这一期是付费或私有内容，或没有公开音频地址，停止处理。")

    if args.download:
        audio = os.path.join(work, "audio.m4a")
        if os.path.exists(audio) and os.path.getsize(audio) > 0:
            print("音频已存在，跳过下载。")
        else:
            download(info["audio_url"], audio)
        print(f"音频：{audio}")


if __name__ == "__main__":
    main()
