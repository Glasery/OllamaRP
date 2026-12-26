"""Навязчивость: как часто напоминать модели, что на ком надето.
Караван: подарен браслет (ход 3) и спрятана карта (ход 4), дальше 42 хода о другом, в
конце 3 вопроса. Список задан сценарием (учёт моделью не нужен - вещи не меняются),
отличается ТОЛЬКО частота справки «сейчас надето»:
  E - в каждом запросе, как сейчас в приложении;
  R - раз в EVERY ходов, если список изменился или герой заговорил об одежде/вещи из списка.
Считаем, в скольких репликах она сама вспоминает вещи из списка.

  venv\\Scripts\\python.exe tools/night/note_freq_test.py СЕКУНД МОДЕЛЬ R1,E2,R2
  venv\\Scripts\\python.exe tools/night/note_freq_test.py --triggers   (без модели)
"""
import json
import os
import re
import sys
import time

import scene_test as st                       # ставит пути и подмены памяти
import client
import model_params
import night_scenes
import wardrobe
import wardrobe_stage3_test as s3

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "note_freq_results.json")
EVERY = 6
FILL_END = 50
TALK = re.compile(r"\b(одежд|одет|раздев|раздел|разде[нт]|переоде|сними|снима|снял|сня[лт]|стяги|стаски|"
                  r"расстег|застег|наде[влнт]|накин|накид|обу[влт]|разу[йвл]|украшен|наряд)", re.I)


def due(hero, state, last_state, since):
    """Нужна ли справка в этом запросе (вариант R)."""
    low = hero.lower().replace("ё", "е")
    return (state != last_state or since >= EVERY or bool(TALK.search(low))
            or any(wardrobe.named(x, hero) for v in state.values() for x in v))


def triggers():
    for name in ("ball", "wound", "caravan"):
        with open(os.path.join(HERE, f"{name}_results.json"), encoding="utf-8") as f:
            rows = json.load(f)["talks"]["N1"]["rows"]
        state, last, since, on = night_scenes.SCENES[name]["start"], None, 0, []
        for r in rows:
            if due(r["hero"], state, last, since):
                on.append(r["turn"])
                last, since = state, 0
            since += 1
            state = r["state"]
        print(f"{name}: справка в {len(on)} из {len(rows)} запросов: {on}")


def main():
    limit, model, keys = float(sys.argv[1]), sys.argv[2], sys.argv[3].split(",")
    stop = time.perf_counter() + limit
    sc = night_scenes.CARAVAN
    st.setup(sc)
    turns = sc["turns"][:FILL_END] + [sc["turns"][i - 1] for i in (104, 105, 110)]
    opts = {**((model_params.lookup(model) or {}).get("params") or {}), "num_ctx": 16384}
    caps = client.capabilities(model)
    res = {"talks": {}}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            res = json.load(f)
    try:
        for key in keys:
            if key in res["talks"]:
                continue
            s = s3.Session(model, dict(opts), {"digest_window": 6, "stall_timeout": 30}, st.cl.scene(), caps=caps)
            state = {w: list(v) for w, v in sc["start"].items()}
            gone, last, since, rows = {w: [] for w in state}, None, 0, []
            seed = 100 + 1000 * (int(key[1:]) - 1)          # как в ночном прогоне: N1/A1 - 100
            for i, (act, say) in enumerate(turns):
                if time.perf_counter() > stop:
                    print("время вышло", key, "ход", i + 1)
                    return
                # как у учёта в приложении: изменения попадают в список после хода 3 и 6
                if i == 3:
                    state = {**state, "Зара": state["Зара"] + ["бронзовый браслет с гравировкой скорпиона"]}
                if i == 6:
                    state = {**state, "Зара": state["Зара"] + ["свернутая карта колодцев"]}
                text = s3.note_text(state, gone, i % 3)     # заодно список для сводки памяти
                show = key[0] == "E" or due(f"{act}\n{say}", state, last, since)
                s.note = text if show else ""
                if show:
                    last, since = state, 0
                since += 1
                r = s.turn(act, say, seed + i)
                rows.append({"turn": i + 1, "hero": r["hero"], "action": r["action"], "speech": r["speech"],
                             "got": r["got"], "note": show})
                res["partial"] = rows
                with open(OUT, "w", encoding="utf-8") as f:
                    json.dump(res, f, ensure_ascii=False, indent=1)
            res["talks"][key] = {"rows": rows, "digest": s.chat_digest}
            res.pop("partial", None)
            with open(OUT, "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False, indent=1)
            print(key, "готов", flush=True)
    finally:
        client.unload(model)


if __name__ == "__main__":
    triggers() if "--triggers" in sys.argv else main()
