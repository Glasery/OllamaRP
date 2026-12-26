"""Стенд динамической памяти персонажа: повтор сохранённых входов (сводок памяти
диалога) из прогонов tools/model_bench, разные варианты запроса обновления.

Каждая «цепочка» - две сводки одного прогона, как в приложении: память пустая ->
обновление по сводке 1 -> обновление по сводке 2. Оценка - сколько из 7 фактов
сценария (scenarios.FACTS), которые ЕСТЬ во входных сводках, дожили до итоговой
памяти. Плюс размер памяти и число пунктов.

Запуск: venv\\Scripts\\python.exe tools/dyn_memory_bench.py OUT.json MODEL [варианты] [повторы]
"""
import json
import os
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools", "model_bench"))
import dynamic_memory as dm          # noqa: E402
import ollama_client as oc           # noqa: E402
from scenarios import FACTS          # noqa: E402

RUNS = os.path.join(ROOT, "tools", "model_bench", "results", "runs")
CHAINS = [  # новые промпты памяти (2026-12-20) + пара старых для разнообразия
    "arsenal_26b_q6__full-premedium__presence-r3", "arsenal_26b_q6__full-premedium__presence-r4",
    "arsenal_26b_q6__full-premedium__user-r3", "arsenal_26b_q6__full-premedium__user-r4",
    "orion_26b_q6__full-premedium__card", "orion_26b_q6__full-premedium__presence",
    "arsenal_26b_q6__full-premedium__cold", "arsenal_26b_q6__full-premedium__hot",
]
CHAR, HERO = "Ярна", "Алексей"
LIMIT = dm.DYN_MEMORY_LIMIT
NOCAP_OLD = "(обычно 1-7 на все разделы)"
NOCAP_NEW = "(столько, сколько есть важного нового; мелочи - не надо)"

VARIANTS = {
    "base": {},
    "nocap": {"nocap": True},
    "check": {"checklist": True},
    "both": {"nocap": True, "checklist": True},
}


def load_chain(name):
    d = json.load(open(os.path.join(RUNS, name + ".json"), encoding="utf-8"))
    ev = [e for t in d["turns"] for e in (t.get("memory_events") or [])] + list(d.get("flush_events") or [])
    src = [e["source"] for e in ev if str(e.get("kind", "")).startswith("dyn") and e.get("source")]
    return src[:2]


def facts_in(text):
    low = (text or "").lower().replace("ё", "е")
    return {k for k, keys in FACTS.items() if any(x.strip().replace("ё", "е") in low for x in keys)}


def ask(model, msgs, schema, num_predict):
    opts = {"temperature": 0.2, "num_predict": num_predict, "num_ctx": 16384}
    out, t0 = [], time.time()
    for ch in oc.chat_stream(model, msgs, options=opts, think=False, keep_alive="30m",
                             response_format=schema):
        if isinstance(ch, str):
            out.append(ch)
    return "".join(out), time.time() - t0


def update(model, cur, src, v):
    old_spec = dm._FORMAT_SPEC_DELTA
    if v.get("nocap"):
        assert NOCAP_OLD in old_spec
        dm._FORMAT_SPEC_DELTA = old_spec.replace(NOCAP_OLD, NOCAP_NEW)
    try:
        mode = dm.choose_mode(cur, LIMIT, "ru")
        msgs = dm.build_messages(CHAR, HERO, cur, [src], limit=LIMIT, lang="ru", mode=mode,
                                 checklist=bool(v.get("checklist")))
    finally:
        dm._FORMAT_SPEC_DELTA = old_spec
    schema, npred = ((dm.DYN_DELTA_SCHEMA, 900) if mode == "delta"
                     else (dm.DYN_SCHEMA, int(LIMIT / 1.5) + 600))
    raw, sec = ask(model, msgs, schema, npred)
    status, new = dm.interpret_reply(raw, cur, LIMIT, "ru", mode)
    return status, (new if status == "changed" else cur), raw, sec


def main():
    out_path, model = sys.argv[1], sys.argv[2]
    names = sys.argv[3].split(",") if len(sys.argv) > 3 and sys.argv[3] else list(VARIANTS)
    reps = int(sys.argv[4]) if len(sys.argv) > 4 else 1
    res = json.load(open(out_path, encoding="utf-8")) if os.path.exists(out_path) else {"rows": []}
    done = {(r["variant"], r["chain"], r["rep"]) for r in res["rows"]}
    chains = {c: load_chain(c) for c in CHAINS}
    for rep in range(reps):
        for c, srcs in chains.items():
            if len(srcs) < 2:
                continue
            for vn in names:
                if (vn, c, rep) in done:
                    continue
                cur, steps = "", []
                for s in srcs:
                    status, cur, raw, sec = update(model, cur, s, VARIANTS[vn])
                    steps.append({"status": status, "sec": round(sec, 1), "raw": raw})
                need = facts_in("\n".join(srcs))
                got = facts_in(cur) & need
                row = {"variant": vn, "chain": c, "rep": rep, "need": sorted(need), "got": sorted(got),
                       "lost": sorted(need - got), "chars": len(cur),
                       "items": sum(1 for ln in cur.splitlines() if ln.strip().startswith("-")),
                       "memory": cur, "steps": steps}
                res["rows"].append(row)
                json.dump(res, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
                print(f"{vn:6} {c[-28:]:28} {len(got)}/{len(need)} lost={row['lost']} "
                      f"{row['chars']}симв {row['items']}п {[s['sec'] for s in steps]}", flush=True)
    print("\nИТОГ по вариантам:")
    for vn in names:
        rows = [r for r in res["rows"] if r["variant"] == vn]
        g, n = sum(len(r["got"]) for r in rows), sum(len(r["need"]) for r in rows)
        if rows:
            print(f"  {vn:6} {g}/{n} = {100 * g / max(1, n):.0f}%  ср. размер "
                  f"{sum(r['chars'] for r in rows) // len(rows)} симв, пунктов "
                  f"{sum(r['items'] for r in rows) / len(rows):.1f}")


if __name__ == "__main__":
    main()
