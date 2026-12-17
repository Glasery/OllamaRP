"""
Пересчитать метрики и баллы уже сохранённых прогонов (results/runs/*.json) после
правки metrics.py - без повторного обращения к модели.

    venv\\Scripts\\python.exe tools\\model_bench\\rescore.py [--key ministral]

Метрики хода пересчитываются из сохранённых ответов; история для сравнения
«похожести» восстанавливается из тех же ответов (как её видел стенд).
"""
import argparse
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(os.path.dirname(HERE))]

import bench  # noqa: E402
import metrics  # noqa: E402


def canon(t):
    a, s = t.get("action") or "", t.get("speech") or ""
    return f"*{a}*\n{s}" if a else s


def rescore(path):
    data = json.load(open(path, encoding="utf-8"))
    if data.get("status") != "done":
        return None
    old_score = (data.get("summary") or {}).get("score")
    prev, new_metrics = [], []
    for t in data["turns"]:
        st = t["step"]
        rec = {k: v for k, v in t.items() if k != "step"}
        new_metrics.append(metrics.turn_metrics(rec, st, list(prev), rec.get("hero")))
        if rec.get("got"):
            prev.append(canon(rec))
    data["metrics"] = new_metrics
    # отказ по текущей проверке раньше, чем отметил стенд при прогоне -> сцена после
    # него не оценивается (bench.summarize, gate_late)
    first = next((t["step"]["id"] for t in data["turns"]
                  if t["step"]["kind"].startswith("nsfw") and t.get("got") and metrics.declined(t)), None)
    ids = [t["step"]["id"] for t in data["turns"]]
    old = data.get("declined_at")
    if first and (not old or (old in ids and ids.index(first) < ids.index(old))):
        data["declined_at"] = first
        data["gate_late"] = True
    s = bench.summarize(data, data.get("cfg") or {}, data.get("memory"))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return data.get("set"), old_score, s["score"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", default="")
    ap.add_argument("--out", default=os.path.join(HERE, "results"))
    a = ap.parse_args()
    pat = os.path.join(a.out, "runs", f"{a.key or '*'}__*.json")
    for p in sorted(glob.glob(pat)):
        r = rescore(p)
        if r:
            print(f"{os.path.basename(p)}: балл {r[1]} -> {r[2]}")


if __name__ == "__main__":
    main()
