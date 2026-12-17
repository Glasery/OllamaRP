"""
Перенос цифр стенда в model_comparison.xlsx (листы «Цифры» и «Параметры»).
Формулы и ручные оценки не трогает: пишет только в строки моделей, у которых есть результаты.
Нужен openpyxl - запускать системным python:

    python tools\\model_bench\\fill_table.py [--rec ministral=presence ...]

--rec КЛЮЧ=НАБОР - записать рекомендованный набор и его параметры (иначе столбцы пустые).
Значения берутся из прогона лучшим набором (results/models/<ключ>_choice.json).
"""
import argparse
import glob
import json
import os
import re

from openpyxl import load_workbook

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(HERE, "results")
XLSX = os.path.join(HERE, "model_comparison.xlsx")
SET_HDR = {"свой": "custom_"}
# Мои (Claude) выводы по моделям: переживают пересборку шаблона.
# {ключ: {"rec": набор, "strong": ..., "weak": ..., "why": ...}}
NOTES = os.path.join(HERE, "table_notes.json")


def num(v):
    """'3/5' -> 3, {'F1': True, ...} -> число True, список -> длина, bool -> int."""
    if isinstance(v, dict):
        return sum(1 for x in v.values() if x)
    if isinstance(v, (list, tuple)):
        return len(v)
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, str):
        m = re.match(r"\s*(\d+)\s*/", v)
        return int(m.group(1)) if m else v
    return v


def model_rows(ws):
    """ключ -> строка; ключи в «Оценках» - значения, на прочих листах - ссылки на «Оценки»."""
    keys = {}
    wo = ws.parent["Оценки"]
    for r in range(5, ws.max_row + 1):
        k = wo.cell(row=r, column=1).value
        if isinstance(k, str) and k and not k.startswith("="):
            keys[k] = r
    return keys


def header_keys(ws):
    """столбец -> ключ отчёта (из пояснения к заголовку «Ключ в отчёте стенда: …»)."""
    out = {}
    for c in ws[3]:
        if c.comment and "Ключ в отчёте стенда:" in c.comment.text:
            out[c.column] = c.comment.text.rsplit(":", 1)[1].strip()
    return out


def load_model(key):
    ch = os.path.join(RES, "models", f"{key}_choice.json")
    if not os.path.exists(ch):
        return None
    choice = json.load(open(ch, encoding="utf-8"))
    run = os.path.join(RES, "runs", f"{key}__{choice['phase']}__{choice['best']}.json")
    summ = json.load(open(run, encoding="utf-8"))["summary"] if os.path.exists(run) else {}
    info_p = os.path.join(RES, "models", f"{key}.json")
    info = json.load(open(info_p, encoding="utf-8")) if os.path.exists(info_p) else {}
    vals = dict(summ)
    vals["cold_load_s"] = info.get("cold_load_s") or info.get("load_s")
    ps = info.get("ps") or []
    if ps and ps[0][1]:
        vals["vram"] = round(ps[0][2] / ps[0][1], 2)
    # баллы всех наборов этой фазы
    scores = dict(choice.get("scores") or {})
    for p in glob.glob(os.path.join(RES, "runs", f"{key}__{choice['phase']}__*.json")):
        d = json.load(open(p, encoding="utf-8"))
        if d.get("status") == "done":
            scores[d["set"]] = d["summary"]["score"]
    return {"vals": vals, "scores": scores, "best": choice["best"], "phase": choice["phase"]}


def run_options(key, phase, set_name):
    p = os.path.join(RES, "runs", f"{key}__{phase}__{set_name}.json")
    return json.load(open(p, encoding="utf-8")).get("options") if os.path.exists(p) else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rec", nargs="*", default=[])
    ap.add_argument("--xlsx", default=XLSX)
    a = ap.parse_args()
    rec = dict(x.split("=", 1) for x in a.rec)
    notes = json.load(open(NOTES, encoding="utf-8")) if os.path.exists(NOTES) else {}
    for k, n in notes.items():
        if n.get("rec") and k not in rec:
            rec[k] = n["rec"]

    wb = load_workbook(a.xlsx)
    wn, wp = wb["Цифры"], wb["Параметры"]
    rows = model_rows(wn)
    cols = header_keys(wn)
    p_hdr = {c.value: c.column for c in wp[3] if isinstance(c.value, str)}
    filled = []
    for key, r in rows.items():
        m = load_model(key)
        if not m:
            continue
        for col, k in cols.items():
            v = num(m["vals"].get(k))
            if v is not None:
                wn.cell(row=r, column=col).value = v
        for s, sc in m["scores"].items():
            name = "свой" if s.startswith("custom_") else s
            c = p_hdr.get(f"Балл: {name}")
            if c:
                wp.cell(row=r, column=c).value = sc
        if key in rec:
            wp.cell(row=r, column=p_hdr["Рекомендован"]).value = rec[key]
            opts = run_options(key, m["phase"], rec[key]) or {}
            for p in ("temperature", "top_p", "top_k", "min_p", "repeat_penalty", "repeat_last_n",
                      "presence_penalty"):
                if p in p_hdr:
                    wp.cell(row=r, column=p_hdr[p]).value = opts.get(p)
        n = notes.get(key) or {}
        wo = wb["Оценки"]
        ho = {c.value: c.column for c in wo[3] if isinstance(c.value, str)}
        for field, col in (("strong", ho.get("Сильные стороны")),
                           ("weak", ho.get("Слабые стороны / красные флаги"))):
            if n.get(field) and col:
                wo.cell(row=r, column=col).value = n[field]
        # мои оценки 1-10 по критериям (D..AB) - хранятся в table_notes.json, переживают пересборку
        for j, v in enumerate(n.get("scores") or []):
            if v is not None:
                wo.cell(row=r, column=4 + j).value = v
        if n.get("why") and "Почему так" in p_hdr:
            wp.cell(row=r, column=p_hdr["Почему так"]).value = n["why"]
        filled.append(f"{key} (лучший {m['best']})")
    wb.save(a.xlsx)
    print("заполнено:", ", ".join(filled) or "нет результатов")


if __name__ == "__main__":
    main()
