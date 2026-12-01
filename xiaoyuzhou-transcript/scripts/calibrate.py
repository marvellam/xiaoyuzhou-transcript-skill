"""用官方章节时间码校准句级时间码。

两步用法：
    1. python calibrate.py <工作目录> --candidates
       对每个官方章节，列出插值时间附近的候选句子（带句子序号），用于判断章节从哪一句开始。
    2. 把判断结果写进 <工作目录>/anchors.json：
           [{"sentence": 12, "seconds": 51}, {"sentence": 80, "seconds": 283}, ...]
       然后运行 python calibrate.py <工作目录>
       锚点之间分段线性映射，最后一个锚点之后整体平移。

输出：
    sentences_calibrated.json  [{"seconds", "time", "text"}]
    timeline.txt               每行 [HH:MM:SS] 句子
"""
import argparse
import bisect
import json
import os
import sys

WINDOW = 90  # 候选句搜索范围：章节时间前后各多少秒


def hms(sec):
    sec = max(0, int(round(sec)))
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def load(work, name):
    with open(os.path.join(work, name), encoding="utf-8") as f:
        return json.load(f)


def show_candidates(work):
    sentences = load(work, "sentences.json")
    chapters = load(work, "episode.json")["chapters"]
    if not chapters:
        print("shownotes 里没有章节时间码，跳过校准，直接使用插值时间。")
        return
    for c in chapters:
        print(f"\n=== 章节 {c['time']} {c['title']}")
        for i, s in enumerate(sentences):
            if abs(s["seconds"] - c["seconds"]) <= WINDOW:
                print(f"  #{i:<5} [{hms(s['seconds'])}] {s['text'][:60]}")


def calibrate(work):
    sentences = load(work, "sentences.json")
    path = os.path.join(work, "anchors.json")
    anchors = sorted(load(work, "anchors.json"), key=lambda a: a["sentence"]) if os.path.exists(path) else []

    # 锚点：插值时间 → 官方时间。开头固定在 0
    xs, ys = [0.0], [0.0]
    for a in anchors:
        x = sentences[a["sentence"]]["seconds"]
        if x > xs[-1] and a["seconds"] > ys[-1]:
            xs.append(x)
            ys.append(float(a["seconds"]))
        else:
            print(f"跳过不单调的锚点：{a}")

    def remap(t):
        if len(xs) == 1:
            return t
        k = bisect.bisect_right(xs, t) - 1
        if k >= len(xs) - 1:
            return t + (ys[-1] - xs[-1])
        x0, x1, y0, y1 = xs[k], xs[k + 1], ys[k], ys[k + 1]
        return y0 + (t - x0) * (y1 - y0) / (x1 - x0)

    for x, y in zip(xs[1:], ys[1:]):
        print(f"锚点 插值 {hms(x)} → 官方 {hms(y)}（偏差 {y - x:+.0f} 秒）")

    out = [{"seconds": round(remap(s["seconds"]), 1), "time": hms(remap(s["seconds"])), "text": s["text"]}
           for s in sentences]
    with open(os.path.join(work, "sentences_calibrated.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    with open(os.path.join(work, "timeline.txt"), "w", encoding="utf-8") as f:
        f.writelines(f"[{s['time']}] {s['text']}\n" for s in out)
    print(f"使用 {len(xs) - 1} 个锚点，输出 sentences_calibrated.json 和 timeline.txt")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("work")
    ap.add_argument("--candidates", action="store_true", help="列出各章节附近的候选句")
    args = ap.parse_args()
    if args.candidates:
        show_candidates(args.work)
    else:
        calibrate(args.work)


if __name__ == "__main__":
    main()
