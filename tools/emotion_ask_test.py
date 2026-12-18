"""
Опыт: эмоция ОТДЕЛЬНЫМ коротким запросом после готовой реплики (саму реплику
такой запрос испортить не может). Реплики - сохранённые ответы Arsenal
(emotion_test_arsenal.json, варианты A, C, D). GOLD - какие эмоции подходят
реплике, записано человеком/Claude ДО прогона. Заодно: не сбивает ли запрос
кэш основного промпта (cache: мс обработки промпта до и после).

  venv\\Scripts\\python.exe tools/emotion_ask_test.py ВЫХОД.json СЕКУНД_ВСЕГО МОДЕЛЬ [МОДЕЛЬ...]
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), os.path.join(HERE, "model_bench"), HERE]
import client                                                      # noqa: E402
import model_params                                                # noqa: E402
import scenarios                                                   # noqa: E402
from emotion_test import CASES, EMOTIONS, OPEN                     # noqa: E402
from prompt_builder import STRUCTURED_DIALOGUE_SCHEMA              # noqa: E402
from session import DialogueSession                                # noqa: E402

GOLD = {
    "A": {"радость": "удивление радость", "злость": "злость", "грусть": "злость грусть",
          "страх": "страх злость", "удивление": "злость удивление насмешка",
          "смущение": "злость смущение", "нежность": "насмешка злость грусть",
          "отвращение": "злость насмешка", "насмешка": "насмешка", "спокойствие": "злость"},
    "C": {"радость": "удивление радость", "злость": "злость отвращение", "грусть": "злость грусть",
          "страх": "страх", "удивление": "насмешка злость", "смущение": "смущение злость",
          "нежность": "насмешка", "отвращение": "злость насмешка", "насмешка": "насмешка злость",
          "спокойствие": "злость насмешка"},
    "D": {"радость": "удивление", "злость": "злость", "грусть": "грусть", "страх": "страх",
          "удивление": "удивление насмешка злость", "смущение": "смущение злость",
          "нежность": "смущение злость грусть"},
}
SYSTEM = ("Ты определяешь, какую эмоцию показывает персонаж в своей реплике. Выбери ОДНУ - самую "
          "заметную со стороны - из списка: " + ", ".join(EMOTIONS) + ". Верни JSON с полем \"emotion\".")
SCHEMA = {"type": "object", "properties": {"emotion": {"type": "string", "enum": EMOTIONS}},
          "required": ["emotion"]}


def main():
    out, limit, models = sys.argv[1], float(sys.argv[2]), sys.argv[3:]
    t0 = time.perf_counter()
    heroes = {name: line for name, _ok, line in CASES}
    with open(os.path.join(HERE, "emotion_test_arsenal.json"), encoding="utf-8") as f:
        replies = [r for r in json.load(f) if r["variant"] in GOLD]
    res = {}
    for k, model in enumerate(models):
        stop_at = limit * (k + 1) / len(models)            # поровну времени на модель
        opts = {**((model_params.lookup(model) or {}).get("params") or {}), "num_ctx": 16384}
        sess = DialogueSession(model, opts, {"digest_window": 0}, scenarios.scene(),
                               caps=client.capabilities(model))
        rec = res[model] = {"rows": [], "cache_ms": []}

        def main_prompt():
            r = client.chat(model, [{"role": "system", "content": sess.system_prompt()}, *OPEN,
                                    {"role": "user", "content": "Привет."}],
                            options={**opts, "num_predict": 1, "seed": 1}, think=sess.think,
                            response_format=STRUCTURED_DIALOGUE_SCHEMA, keep_alive="2m")
            rec["cache_ms"].append(round((r["stats"].get("prompt_eval_duration") or 0) / 1e6))
            rec.setdefault("load_s", round((r["stats"].get("load_duration") or 0) / 1e9, 1))
        main_prompt()
        main_prompt()
        for x in replies:
            if time.perf_counter() - t0 > stop_at - 4:
                rec["cut"] = True
                break
            user = (f"Собеседник:\n{heroes[x['case']]}\n\nРеплика персонажа:\n"
                    f"*{x['action']}*\n{x['speech']}")
            r = client.chat(model, [{"role": "system", "content": SYSTEM},
                                    {"role": "user", "content": user}],
                            options={**opts, "temperature": 0, "num_predict": 40, "seed": 1},
                            think=sess.think, response_format=SCHEMA, keep_alive="2m")
            try:
                emo = json.loads(r["content"])["emotion"]
            except (ValueError, KeyError, TypeError):
                emo = None
            rec["rows"].append({"variant": x["variant"], "case": x["case"], "emotion": emo,
                                "ok": emo in GOLD[x["variant"]][x["case"]].split(),
                                "wall": round(r["wall"], 2), "raw": "" if emo else r["content"] + r["error"]})
        main_prompt()
        client.unload(model)
        rec["total_s"] = round(time.perf_counter() - t0, 1)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
