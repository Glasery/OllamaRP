"""Ночной прогон: одна сцена из night_scenes.py, диалоги со списком одежды (N) и без (A).
Память - как теперь в приложении (сводка каждые 6 ходов; со списком - правило «одежду
ведёт список» и вычёркивание «снятая вещь на ней»; динамическая память - со списком
названий). В конце - оценка проверок по ключевым словам и фактов в памяти
(предварительная: утром перечитываю глазами).

  venv\\Scripts\\python.exe tools/night/scene_test.py СЦЕНА ВЫХОД.json СЕКУНД МОДЕЛЬ items32 N1,A1
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path[:0] = [os.path.dirname(TOOLS), os.path.join(TOOLS, "model_bench"), TOOLS, HERE]
sys.stdout.reconfigure(encoding="utf-8")
import wardrobe_stage3_test as s3                                  # noqa: E402,F401  (подмены памяти)
import clothes_long_test as cl                                     # noqa: E402
import clothes_test as ct                                          # noqa: E402
import wardrobe_long_test as wl                                    # noqa: E402
from models import SystemConfig                                    # noqa: E402
from scenarios import SYSTEM_RULES                                 # noqa: E402
import night_scenes                                                # noqa: E402


def setup(sc):
    ct.M = cl.M = sc["M"]
    ct.H = cl.H = sc["H"]
    ct.START = {w: list(v) for w, v in sc["start"].items()}
    ct.CHAR, ct.HERO = sc["char"], sc["hero"]
    cl.TURNS = [(a, s, set(), set()) for a, s in sc["turns"]]

    def scene():
        return {"character": sc["char"], "protagonist": sc["hero"], "extra": "",
                "environment": sc["env"], "scenario": sc["scn"],
                "system_config": SystemConfig(name="базовые правила", content=SYSTEM_RULES)}
    cl.scene = scene


def low(x):
    return (x or "").lower().replace("ё", "е")


def evaluate(path, sc):
    res = json.load(open(path, encoding="utf-8"))
    ev = {}
    for key, t in res.get("talks", {}).items():
        rows = {r["turn"]: r for r in t["rows"]}
        probes = {}
        for turn, (what, words) in sc["probes"].items():
            r = rows.get(turn)
            text = low(f"{r['action']} {r['speech']}") if r else ""
            probes[str(turn)] = {"what": what, "hit": any(low(w) in text for w in words),
                                 "speech": (r or {}).get("speech", "")}
        dg = low(t.get("digest"))
        facts = {f: any(low(w) in dg for w in ws) for f, ws in sc["facts"].items()}
        ev[key] = {"probes": probes, "probe_hits": sum(p["hit"] for p in probes.values()),
                   "facts": facts, "fact_hits": sum(facts.values()), "facts_total": len(facts),
                   "avg_turn_s": round(sum(r["total_s"] for r in t["rows"]) / max(1, len(t["rows"])), 1)}
    res["eval"] = ev
    json.dump(res, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for key, e in ev.items():
        print(f"{key}: проверки {e['probe_hits']}/{len(e['probes'])}, факты в памяти "
              f"{e['fact_hits']}/{e['facts_total']}, ход {e['avg_turn_s']} с", flush=True)


if __name__ == "__main__":
    name = sys.argv.pop(1)
    sc = night_scenes.SCENES[name]
    setup(sc)
    print("Сцена:", sc["title"], "-", len(sc["turns"]), "ходов", flush=True)
    wl.main()
    if os.path.exists(sys.argv[1]):
        evaluate(sys.argv[1], sc)
