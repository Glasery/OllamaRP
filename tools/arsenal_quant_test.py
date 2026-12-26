"""Arsenal Q5_K_M против Q4_K_M: сколько помещается на видеокарту, скорость, ответы
на 10 ситуаций из emotion_test.py (одинаковые seed). Плюс Q5 с 12 потоками и с
контекстом 12288 (по 3 ситуации).
  venv\\Scripts\\python.exe tools/arsenal_quant_test.py ВЫХОД.json СЕКУНД"""
import json
import os
import sys
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), os.path.join(HERE, "model_bench"), HERE]
import client                                                      # noqa: E402
import model_params                                                # noqa: E402
import scenarios                                                   # noqa: E402
from emotion_test import CASES, OPEN                               # noqa: E402
from ollama_client import OLLAMA_URL                               # noqa: E402
from prompt_builder import STRUCTURED_DIALOGUE_SCHEMA              # noqa: E402
from session import DialogueSession                                # noqa: E402

Q5 = "hf.co/ReadyArt/Omega-Arsenal-12B-GGUF:Q5_K_M"
Q4 = "hf.co/ReadyArt/Omega-Arsenal-12B-GGUF:Q4_K_M"
PLAN = [("Q5", Q5, {}, 10), ("Q4", Q4, {}, 10), ("Q5, 12 потоков", Q5, {"num_thread": 12}, 3),
        ("Q5, контекст 12288", Q5, {"num_ctx": 12288}, 3)]


def main():
    out, limit = sys.argv[1], float(sys.argv[2])
    t0, res = time.perf_counter(), []
    params = (model_params.lookup(Q5) or {}).get("params") or {}
    card = DialogueSession(Q5, {}, {"digest_window": 0}, scenarios.scene()).system_prompt()
    for name, model, extra, n in PLAN:
        opts = {**params, "num_ctx": 16384, "num_predict": 500, **extra}
        # прогрев: загрузка модели и карточки в кэш в замер не входят
        client.chat(model, [{"role": "system", "content": card}, {"role": "user", "content": "..."}],
                    options={**opts, "num_predict": 5}, think=False)
        ps = requests.get(OLLAMA_URL + "/api/ps", timeout=10).json()["models"]
        m = next(x for x in ps if x["name"] == model)
        row = {"name": name, "size": m["size"], "vram": m["size_vram"], "ctx": m.get("context_length"), "replies": []}
        res.append(row)
        for i, (case, _ok, line) in enumerate(CASES[:n]):
            if time.perf_counter() - t0 > limit:
                break
            r = client.chat(model, [{"role": "system", "content": card}, *OPEN, {"role": "user", "content": line}],
                            options={**opts, "seed": 1000 + i}, think=False, response_format=STRUCTURED_DIALOGUE_SCHEMA)
            s = r["stats"]
            row["replies"].append({"case": case, "content": r["content"], "error": r["error"], "wall": round(r["wall"], 2),
                                   "gen": s.get("eval_count"), "tps": round((s.get("eval_count") or 0) / max((s.get("eval_duration") or 1) / 1e9, 1e-9), 1)})
            with open(out, "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False, indent=1)
        client.unload(model)
        for _ in range(60):                 # дождаться, пока видеопамять освободится
            if not requests.get(OLLAMA_URL + "/api/ps", timeout=10).json()["models"]:
                break
            time.sleep(0.5)
    print("total", round(time.perf_counter() - t0, 1))


if __name__ == "__main__":
    main()
