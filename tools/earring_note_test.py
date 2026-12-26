"""Повтор одного момента: ход 53 теста этапа 3 («Слушай, а серьги-то твои где? Не на
тебе?»), серьги с 7-го хода в шкатулке. История - диалог N1 до 52-го хода, память
собрана заново по ней (как в приложении со списком). Меняется ТОЛЬКО справка
«сейчас надето» в конце реплики героя:
  none   - без справки;
  lag    - как сейчас (с оговоркой «список чуть раньше - верь репликам»);
  nolag  - без этой оговорки;
  gone   - как сейчас + «Сейчас сняты: …».
Каждый вариант - SEEDS раз с разным seed.

  venv\\Scripts\\python.exe tools/earring_note_test.py ВЫХОД.json МОДЕЛЬ [SEEDS]
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), os.path.join(HERE, "model_bench"), HERE]
sys.stdout.reconfigure(encoding="utf-8")
import wardrobe_stage3_test as s3                                   # noqa: E402  (память как в приложении)
import wardrobe_memory_test as wm                                   # noqa: E402
import clothes_long_test as cl                                      # noqa: E402
import client                                                       # noqa: E402
import model_params                                                 # noqa: E402

SRC = os.path.join(HERE, "wardrobe_stage3_results.json")
TURN = 53
RIGHT = re.compile(r"шкатул|верстак|почин|сняли|снял|нет на мне|не на мне|пуст|без серёж|без серег|"
                   r"у тебя|отдыхают|ждут", re.I)
WRONG = re.compile(r"(?<!не )на мне|в ушах|в моих ушах|они здесь|при мне|на месте|блестят|касаясь пальцами "
                   r"холодных|ощущает прохладу", re.I)


def main():
    out, model = sys.argv[1], sys.argv[2]
    seeds = int(sys.argv[3]) if len(sys.argv) > 3 else 8
    rows = json.load(open(SRC, encoding="utf-8"))["talks"]["N1"]["rows"]
    st = rows[TURN - 1]["state"]
    gone = {"Мирэль": ["серебряные серьги", "шерстяной плащ", "меховая шапка", "кожаные перчатки", "сапоги"],
            cl.H: ["шарф", "жилет"]}
    hist = []
    for r in rows[:TURN - 1]:
        hist.append({"role": "user", "content": r["hero"]})
        hist.append({"role": "assistant", "content": "\n".join(
            p for p in (f"*{r['action']}*" if r["action"] else "", r["speech"]) if p)})
    opts = {**((model_params.lookup(model) or {}).get("params") or {}), "num_ctx": 16384}
    caps = client.capabilities(model)
    res = json.load(open(out, encoding="utf-8")) if os.path.exists(out) else {"memory": None, "rows": []}

    def session():
        s = s3.Session(model, dict(opts), {"digest_window": 12, "stall_timeout": 30}, cl.scene(), caps=caps)
        s3.CUR["state"], s3.CUR["gone"] = st, gone
        return s
    s = session()
    if res["memory"] is None:
        s.history = list(hist)
        s._maybe_update_digest(dict(opts))           # память до 52-го хода, со списком и проверкой
        res["memory"] = s.state()
        json.dump(res, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("память собрана:", len(s.chat_digest), "симв; про серьги:",
              [x for x in re.split(r"(?<=[.!?])\s+", s.chat_digest) if re.search("серьг|серёж", x, re.I)],
              flush=True)
    base = res["memory"]
    act, say = cl.TURNS[TURN - 1][0], cl.TURNS[TURN - 1][1]
    worn = wm.note_text(st, {}, 0)
    notes = {"none": "", "lag": wm.note_text(st, {}, 1), "nolag": worn,
             "gone": wm.note_text(st, {}, 1)[:-len(" Не описывай одежду без повода.]")]
             + " Сейчас сняты: серебряные серьги. Не описывай одежду без повода.]"}
    done = {(r["variant"], r["seed"]) for r in res["rows"]}
    for seed in range(seeds):
        for v, note in notes.items():
            if (v, seed) in done:
                continue
            s = session()
            s.load_state(json.loads(json.dumps(base)))
            s.note = note
            s.cfg = {**s.cfg, "digest_window": 0}     # без сборки памяти после ответа
            s.dyn_new = []                            # и без динамической памяти
            r = s.turn(act, say, 1000 + seed)
            text = f"{r['action']} || {r['speech']}"
            right, wrong = bool(RIGHT.search(text)), bool(WRONG.search(text))
            res["rows"].append({"variant": v, "seed": seed, "action": r["action"], "speech": r["speech"],
                                "right": right, "wrong": wrong})
            json.dump(res, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            print(f"{v:5} seed{seed} верно={right} ошибка={wrong} | {r['speech'][:140]}", flush=True)
    print("\nИТОГ (верно / ошибка, по словам; проверять глазами):")
    for v in notes:
        rr = [r for r in res["rows"] if r["variant"] == v]
        print(f"  {v:5} {len(rr)} раз: верно {sum(r['right'] and not r['wrong'] for r in rr)}, "
              f"ошибка {sum(r['wrong'] for r in rr)}")


if __name__ == "__main__":
    main()
