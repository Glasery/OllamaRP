"""Ночной прогон 2026-12-22: ждёт START, гоняет шаги по очереди, к END останавливается.
Каждый шаг продолжает прерванное с того же хода, поэтому повторный запуск ничего не теряет.
Журнал - tools/night/night_log.txt, результаты - tools/night/*.json и model_bench/results.

  venv\\Scripts\\python.exe tools/night/night_run.py [--start 04:00] [--end 09:00] [--now]
"""
import argparse
import datetime as dt
import os
import subprocess

import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PY = os.path.join(ROOT, "venv", "Scripts", "python.exe")
LOG = os.path.join(HERE, "night_log.txt")
ARSENAL = "hf.co/mradermacher/Omega-Arsenal-26B-A4B-Final-i1-GGUF:Q6_K"
ORION = "hf.co/mradermacher/Orion-26B-A4B-v1.1-i1-GGUF:Q6_K"
BENCH = os.path.join(HERE, "bench_step.py")
SCENE = os.path.join(HERE, "scene_test.py")


def scene(name, keys):
    return [PY, SCENE, name, os.path.join(HERE, f"{name}_results.json"), "{LIMIT}", ARSENAL, "items32", keys]


def bench(key, sets, rep=0):
    return [PY, BENCH, key, sets] + ([str(rep)] if rep else [])


# (название, команда, минимум минут, чтобы начинать)
STEPS = [
    ("Бал: стилет, маска в чужом кармане, пароли (со списком и без)", scene("ball", "N1,A1"), 20),
    ("Хижина: рана, обмен шарфом, оберег (со списком и без)", scene("wound", "N1,A1"), 20),
    ("Караван, 110 ходов: подарок и карта в начале, проверки в конце", scene("caravan", "N1,A1"), 40),
    ("Стенд Arsenal с новой памятью (настройки presence и user, 5-й прогон)",
     bench("arsenal_26b_q6", "presence,user", 5), 15),
    ("Orion: полный стенд по остальным наборам",
     bench("orion_26b_q6", "default,user,cold,hot,rep_classic"), 15),
    ("Бал, второй прогон с другой удачей", scene("ball", "N2,A2"), 20),
    ("Хижина, второй прогон", scene("wound", "N2,A2"), 20),
]


def log(msg):
    line = f"{dt.datetime.now():%H:%M:%S} {msg}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def at(hhmm, after=None):
    h, m = map(int, hhmm.split(":"))
    base = after or dt.datetime.now()
    t = base.replace(hour=h, minute=m, second=0, microsecond=0)
    return t if t > base else t + dt.timedelta(days=1)


def keep_awake(on):
    try:
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState((0x80000000 | 0x00000001) if on else 0x80000000)
    except Exception:
        pass


def unload(model):
    try:
        import urllib.request
        import json
        req = urllib.request.Request("http://127.0.0.1:11434/api/generate", method="POST",
                                     data=json.dumps({"model": model, "keep_alive": 0}).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=30).read()
    except Exception as e:
        log(f"   не удалось выгрузить {model}: {e}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="04:00")
    ap.add_argument("--end", default="09:00")
    ap.add_argument("--now", action="store_true", help="не ждать START")
    ap.add_argument("--only", default="", help="номера шагов через запятую (с 1)")
    a = ap.parse_args()
    start = dt.datetime.now() if a.now else at(a.start)
    end = at(a.end, start)
    keep_awake(True)
    log(f"== ночной прогон: старт {start:%d.%m %H:%M}, конец {end:%d.%m %H:%M}")
    try:
        while dt.datetime.now() < start:
            time.sleep(min(30, max(1, (start - dt.datetime.now()).total_seconds())))
        only = {int(x) for x in a.only.split(",") if x}
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        for n, (title, cmd, min_left) in enumerate(STEPS, 1):
            if only and n not in only:
                continue
            left = (end - dt.datetime.now()).total_seconds() - 120     # 2 мин на выгрузку
            if left < min_left * 60:
                log(f"-- шаг {n} пропущен (осталось {left / 60:.0f} мин): {title}")
                continue
            log(f"-> шаг {n}: {title}")
            argv = [str(int(left)) if x == "{LIMIT}" else x for x in cmd]
            t0 = time.time()
            with open(LOG, "a", encoding="utf-8") as f:
                try:
                    rc = subprocess.run(argv, cwd=ROOT, env=env, stdout=f, stderr=subprocess.STDOUT,
                                        timeout=left + 60).returncode
                except subprocess.TimeoutExpired:
                    rc = "время вышло"
            log(f"<- шаг {n}: {rc}, {(time.time() - t0) / 60:.0f} мин")
    finally:
        for m in (ARSENAL, ORION):
            unload(m)
        keep_awake(False)
        log("== конец, модели выгружены")


if __name__ == "__main__":
    main()
