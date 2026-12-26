"""
Грубый отсев: по очереди прогоняет все установленные модели, которых ещё нет в
результатах, и сравнивает их с уже проверенными. Запуск: run_screening.bat.

Сценарий тот же, что в окне стенда (40 ходов, память, предзаполнение «средняя»),
поэтому баллы сравнимы, а прогоны потом не пропадают: окно стенда их увидит и
пропустит. Наборов только два: card (из карточки модели) и user (Settings
пользователя). Сначала card у всех, потом user у всех - после первого круга уже
есть предварительная таблица. Прерванный отсев продолжается с того же хода.
Модели НЕ удаляются, итог - только таблица (results/screening.md).
"""
import argparse
import json
import os
import signal
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bench                  # noqa: E402
import client                 # noqa: E402
import param_sets as ps       # noqa: E402

SETS = ("card", "user")
PHASE = "full-premedium"
BASELINE = "ministral"        # хуже него модели пользователю не нужны
MARGIN = 2.0                  # разброс одного прогона велик: рядом с эталоном не судим
SKIP = ("arsenal",)           # тот же файл, что arsenal_nothink, но с размышлениями


def load_run(out, key, set_name):
    try:
        with open(os.path.join(out, "runs", f"{key}__{PHASE}__{set_name}.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def is_done(run):
    return bool(run) and run.get("status") == "done"


def queue_for(installed, finished, sets=SETS):
    """-> [(набор, ключ)]: установленные и не пройденные; круг за кругом по наборам."""
    keys = [k for k, tag in ps.MODELS if tag in installed and k not in SKIP]
    return [(s, k) for s in sets for k in keys if (k, s) not in finished]


def verdict(scores, base):
    """Вывод по средним баллам ОДНИХ И ТЕХ ЖЕ наборов модели и эталона."""
    if not scores or not base:
        return "нет данных"
    diff = sum(scores) / len(scores) - sum(base) / len(base)
    if diff < -MARGIN:
        return "аутсайдер"
    return "проверить подробнее" if diff > MARGIN else "спорно, около эталона"


def table(out, installed):
    rows = []
    base = {s: load_run(out, BASELINE, s) for s in SETS}
    for key, tag in ps.MODELS:
        if key in SKIP:
            continue
        runs = {s: load_run(out, key, s) for s in SETS}
        done = [s for s in SETS if is_done(runs[s])]
        failed = any((r or {}).get("status") == "failed" for r in runs.values())
        if not done and not failed:
            continue
        sc = {s: runs[s]["summary"]["score"] for s in done}
        common = [s for s in done if is_done(base[s])]
        v = ("эталон" if key == BASELINE else "модель отвечает ошибками" if failed else
             verdict([sc[s] for s in common], [base[s]["summary"]["score"] for s in common]))
        sm = [runs[s]["summary"] for s in done]
        rows.append({"key": key, "avg": sum(sc.values()) / len(sc) if sc else None, "sc": sc, "v": v,
                     "dup": sum(x.get("near_dup", 0) + x.get("dup_retries", 0) for x in sm),
                     "lat": sum(x.get("latin_turns", 0) for x in sm),
                     "ref": sum(x.get("refusals", 0) for x in sm),
                     "wall": max((x.get("wall_med") or 0 for x in sm), default=0),
                     "here": tag in installed})
    rows.sort(key=lambda r: -(r["avg"] if r["avg"] is not None else -999))
    lines = ["| Модель | Средний | " + " | ".join(SETS) + " | Повторы | Латиница | Отказы | Ход, с | Вывод |",
             "|---" * (len(SETS) + 7) + "|"]
    for r in rows:
        cells = [f"{r['sc'][s]:.1f}" if s in r["sc"] else "-" for s in SETS]
        avg = f"{r['avg']:.1f}" if r["avg"] is not None else "-"
        name = ps.TITLES.get(r["key"], r["key"]) + ("" if r["here"] else " (удалена)")
        lines.append(f"| {name} | {avg} | " + " | ".join(cells)
                     + f" | {r['dup']} | {r['lat']} | {r['ref']} | {r['wall']:.0f} | {r['v']} |")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=bench.RESULTS)
    ap.add_argument("--models", default="", help="только эти ключи (через запятую)")
    ap.add_argument("--max-turns", type=int, default=0, help="проба: столько ходов")
    ap.add_argument("--list", action="store_true", help="показать очередь и таблицу, ничего не запускать")
    args = ap.parse_args()
    if not client.version():
        print("Ollama не отвечает. Запустите Ollama и попробуйте снова.")
        return 1
    installed = set(client.installed())
    finished = {(k, s) for k, _ in ps.MODELS for s in SETS if is_done(load_run(args.out, k, s))}
    todo = queue_for(installed, finished)
    if args.models:
        todo = [(s, k) for s, k in todo if k in args.models.split(",")]
    print(f"Осталось прогонов: {len(todo)} (примерно {len(todo) * 15 // 60} ч {len(todo) * 15 % 60:02d} мин, "
          "оценка: по 15 мин)")
    for s, k in todo:
        print(f"  {s:5} {ps.TITLES.get(k, k)}")
    if args.list:
        print("\n" + table(args.out, installed))
        return 0
    stop = threading.Event()

    def on_stop(_sig, _frame):
        print("\nОстанавливаю после текущего хода. Следующий запуск продолжит с этого места.", flush=True)
        stop.set()

    signal.signal(signal.SIGINT, on_stop)
    bench.keep_awake(True)
    try:
        for n, (s, k) in enumerate(todo, 1):
            if stop.is_set():
                break
            print(f"\n===== {n} из {len(todo)}: {ps.TITLES.get(k, k)}, набор {s} =====", flush=True)
            res = bench.Bench(args.out, stop_event=stop).execute({
                "key": k, "sets": ps.sets_for(k, [s]), "scenario": "full", "memory": True,
                "preload": "medium", "max_turns": args.max_turns or None})
            with open(os.path.join(args.out, "screening.md"), "w", encoding="utf-8") as f:
                f.write(table(args.out, installed) + "\n")
            if res.get("status") == "error" and not client.version():
                print("Ollama не отвечает - отсев остановлен, следующий запуск продолжит.")
                break
    finally:
        bench.keep_awake(False)
    print("\n" + table(args.out, installed))
    print("\nТаблица сохранена: " + os.path.join(args.out, "screening.md"))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
