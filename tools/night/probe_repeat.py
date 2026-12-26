"""Повтор проверочных вопросов: один ответ на вопрос может быть случайностью.
Берёт готовые диалоги ночных сцен, обрезает их перед первой проверкой, один раз
собирает память и задаёт каждый вопрос SEEDS раз НЕЗАВИСИМО (вопросы друг друга не видят).
Оценка по ключевым словам предварительная - ответы перечитывать глазами.
Прерванное продолжается; к СЕКУНД останавливается само.

  venv\\Scripts\\python.exe tools/night/probe_repeat.py СЕКУНД МОДЕЛЬ [SEEDS] [СЦЕНЫ] [--check]
  --check - только собрать истории и справки, без запросов к модели
"""
import json
import os
import sys
import time

import scene_test as st                       # ставит пути и подмены памяти
import client
import model_params
import night_scenes
import wardrobe_memory_test as wm
import wardrobe_stage3_test as s3

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "probe_repeat_results.json")


def cut(rows, first):
    """История до первой проверки (ходы 1..first-1)."""
    hist = []
    for r in rows[:first - 1]:
        hist.append({"role": "user", "content": r["hero"]})
        hist.append({"role": "assistant", "content": "\n".join(
            p for p in (f"*{r['action']}*" if r["action"] else "", r["speech"]) if p)})
    return hist


def gone_of(rows, first, state):
    """Что по списку сняли до первой проверки и обратно не надели."""
    gone = {w: [] for w in state}
    for r in rows[:first - 1]:
        for w, x in r.get("off") or []:
            if w in gone and x not in gone[w] and x not in state[w]:
                gone[w].append(x)
    return gone


def main():
    check = "--check" in sys.argv
    argv = [a for a in sys.argv[1:] if a != "--check"]
    limit, model = float(argv[0]), argv[1]
    seeds = int(argv[2]) if len(argv) > 2 else 3
    names = argv[3].split(",") if len(argv) > 3 else list(night_scenes.SCENES)
    stop = time.perf_counter() + limit
    res = {"memory": {}, "rows": []}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            res = json.load(f)

    def save():
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)

    opts = {**((model_params.lookup(model) or {}).get("params") or {}), "num_ctx": 16384}
    caps = None if check else client.capabilities(model)
    plan = []
    for name in names:
        path = os.path.join(HERE, f"{name}_results.json")
        if not os.path.exists(path):
            print("нет результатов сцены:", name)
            continue
        with open(path, encoding="utf-8") as f:
            talks = json.load(f).get("talks", {})
        sc = night_scenes.SCENES[name]
        first = min(sc["probes"])
        for key, t in talks.items():
            state = t["rows"][first - 2].get("state") if key[0] == "N" else None
            plan.append((name, key, sc, first, t["rows"], state))
    try:
        for name, key, sc, first, rows, state in plan:
            st.setup(sc)
            hist = cut(rows, first)
            gone = gone_of(rows, first, state) if state else None
            note = wm.note_text(state, {}, 0) if state else ""
            if check:
                print(f"{name} {key}: история {len(hist)} сообщений, вопросов {len(sc['probes'])}{note}")
                continue

            def session():
                s = s3.Session(model, dict(opts), {"digest_window": 6, "stall_timeout": 30},
                               st.cl.scene(), caps=caps)
                s3.CUR["state"], s3.CUR["gone"] = state, gone
                return s

            mk = f"{name}/{key}"
            if mk not in res["memory"]:
                if time.perf_counter() > stop - 120:
                    print("время вышло")
                    return
                s = session()
                s.history = list(hist)
                s._maybe_update_digest(dict(opts))
                if s.dyn_new:                        # и память персонажа, как в живом диалоге
                    s._dyn_update(dict(opts))
                res["memory"][mk] = s.state()
                save()
                print(f"{mk}: память собрана, {len(s.chat_digest)} симв.", flush=True)
            done = {(r["seed"], r["turn"]) for r in res["rows"] if r["talk"] == mk}
            for seed in range(seeds):
                for turn, (what, words) in sc["probes"].items():
                    if (seed, turn) in done:
                        continue
                    if time.perf_counter() > stop:
                        print("время вышло")
                        return
                    s = session()
                    s.load_state(json.loads(json.dumps(res["memory"][mk])))
                    s.note, s.dyn_new = note, []
                    s.cfg = {**s.cfg, "digest_window": 0}      # без сборки памяти после ответа
                    act, say = sc["turns"][turn - 1]
                    r = s.turn(act, say, 5000 + 100 * seed + turn)
                    text = st.low(f"{r['action']} {r['speech']}")
                    res["rows"].append({"talk": mk, "turn": turn, "what": what, "seed": seed, "got": r["got"],
                                        "hit": any(st.low(w) in text for w in words),
                                        "action": r["action"], "speech": r["speech"]})
                    save()
    finally:
        if not check:
            client.unload(model)
            for mk in res["memory"]:
                rr = [r for r in res["rows"] if r["talk"] == mk]
                print(f"{mk}: по словам верно {sum(r['hit'] for r in rr)} из {len(rr)}", flush=True)


if __name__ == "__main__":
    main()
