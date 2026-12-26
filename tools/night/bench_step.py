"""Шаг ночного прогона для стенда: наборы с суффиксом повтора («presence-r5» - другая удача).

  venv\\Scripts\\python.exe tools/night/bench_step.py КЛЮЧ НАБОРЫ [ПОВТОР]
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "model_bench"))
sys.stdout.reconfigure(encoding="utf-8")
import bench          # noqa: E402
import param_sets     # noqa: E402

key, names = sys.argv[1], [s for s in sys.argv[2].split(",") if s]
rep = int(sys.argv[3]) if len(sys.argv) > 3 else 0
sets = param_sets.sets_for(key, names)
if rep:
    sets = {f"{s}-r{rep}": o for s, o in sets.items()}
assert sets, "нет наборов"
print("наборы:", ", ".join(sets), flush=True)
bench.Bench(bench.RESULTS).execute({"key": key, "sets": sets, "scenario": "full", "memory": True,
                                    "then_full": False, "max_turns": None, "preload": "medium"})
