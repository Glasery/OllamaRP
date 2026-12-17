"""
Обновить таблицу рекомендованных параметров приложения (model_params.json в
корне проекта) по итогам стенда.

    venv\\Scripts\\python.exe tools\\model_bench\\export_params.py --rec ministral=presence

--rec КЛЮЧ=НАБОР  - модель проверена стендом: взять параметры этого набора
                    из её прогона (results/runs/...), отметить источник «стенд».
Модели без проверенной записи получают значения из карточки модели
(param_sets.CARD_SETS) с пометкой «карточка, стендом не проверено».
Уже проверенные записи сохраняются, пока их не перезапишет новый --rec.
"""
import argparse
import glob
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, ROOT]

import model_params  # noqa: E402
import param_sets  # noqa: E402

KEYS = model_params.SAMPLING_KEYS


def pick(opts):
    return {k: opts[k] for k in KEYS if k in opts and opts[k] is not None}


def bench_options(key, set_name, res):
    """Параметры набора из последнего законченного прогона модели."""
    best = None
    for p in glob.glob(os.path.join(res, "runs", f"{key}__*__{set_name}.json")):
        d = json.load(open(p, encoding="utf-8"))
        if d.get("status") == "done" and (best is None or d["finished"] > best["finished"]):
            best = d
    if not best:
        sys.exit(f"нет законченного прогона {key} / {set_name}")
    return pick(best["options"]), best["summary"].get("score"), best.get("phase")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rec", nargs="*", default=[])
    ap.add_argument("--out", default=str(model_params.PARAMS_FILE))
    ap.add_argument("--results", default=os.path.join(HERE, "results"))
    a = ap.parse_args()
    rec = dict(x.split("=", 1) for x in a.rec)

    try:
        doc = json.load(open(a.out, encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    models = doc.get("models") or {}
    today = time.strftime("%Y-%m-%d")
    # arsenal / arsenal_nothink - один тег: берём тот ключ, что указан в --rec
    by_tag = {}
    for key, tag in param_sets.MODELS:
        if tag not in by_tag or (key in rec and by_tag[tag] not in rec):
            by_tag[tag] = key
    for tag, key in by_tag.items():
        old = models.get(tag) or {}
        # ручные пометки (размышления, зрение) - не от стенда, сохраняем
        manual = {k: old[k] for k in ("think", "think_lock", "think_note",
                                      "vision_num_gpu", "vision_note", "params_from") if k in old}
        name = (param_sets.TITLES.get(key, key).replace(" (эталон)", "")
                .replace(" (с размышлениями)", ""))
        if key in rec:
            params, score, phase = bench_options(key, rec[key], a.results)
            models[tag] = {"name": name, "key": key, "verified": True,
                           "source": f"стенд {today}: набор «{rec[key]}» (балл {score}, {phase})",
                           "params": params}
        elif not (models.get(tag) or {}).get("verified") and key in param_sets.CARD_SETS:
            models[tag] = {"name": name, "key": key, "verified": False,
                           "source": "карточка модели на Hugging Face; стендом ещё не проверено",
                           "params": pick(param_sets.CARD_SETS[key])}
        if tag in models:
            models[tag].update(manual)
    # запись-копия (та же модель + зрение): параметры как у исходного тега
    for tag, r in models.items():
        src = models.get(r.get("params_from") or "")
        if src:
            r["params"] = dict(src["params"])
            r["verified"] = src.get("verified", False)
            r["source"] = src.get("source", "") + f" (как у {src.get('name', '')})"
    doc = {"_comment": ("Рекомендованные параметры по моделям для OllamaRP. Обновляется "
                        "tools/model_bench/export_params.py. Применяются, если в Settings "
                        "включено «Рекомендованные параметры модели»."),
           "models": models}
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    for tag, r in models.items():
        print(("ПРОВЕРЕНО " if r.get("verified") else "карточка  ") + r["name"] + ": "
              + model_params.describe(r["params"]))


if __name__ == "__main__":
    main()
