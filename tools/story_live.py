"""«История» по частям на НАСТОЯЩЕЙ модели: окно приложения, временная папка пресетов.
  python tools/story_live.py <лимит, с> <размер 0-5> <plan|stages> [out.md]
plan - этапов нет, план составляет модель; stages - этапы из «Детального сценария»."""
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
__import__("gc").disable()
import gui  # noqa: E402
import i18n  # noqa: E402
import story_run  # noqa: E402
from models import Character, Protagonist, Scenario  # noqa: E402
from storage import PresetStore  # noqa: E402

limit, size, kind = float(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
out = sys.argv[4] if len(sys.argv) > 4 else f"tools/model_bench/results/story_{kind}_{size}.md"
MODEL = os.environ.get("MODEL", "hf.co/mradermacher/Omega-Arsenal-26B-A4B-Final-i1-GGUF:Q6_K")
tmp = Path(tempfile.mkdtemp()); gui.PresetStore = lambda: PresetStore(tmp)
for f in ("showinfo", "showwarning", "showerror"):
    setattr(gui.messagebox, f, lambda *a, **k: print("ОКНО:", a[1:2]))
gui.messagebox.askyesno = lambda *a, **k: True
app = gui.App(); app.geometry("1400x800+0+0"); app.update()
app.model_menu.configure(values=[MODEL]); app.model_var.set(MODEL); app._update_model_caps()
app._on_mode_change("story")
app.active["protagonist"] = Protagonist(name="Артём", personality="смотритель маяка, 35 лет, немногословный, "
                                        "чинит всё своими руками, скрывает, что год назад не зажёг огонь вовремя")
app.story_characters = [Character(name="Марта", personality="капитан рыбацкой шхуны, 32 года, резкая и смешливая, "
                                  "не верит в приметы, ищет пропавшего брата")]
sc = {"name": "Маяк", "base_scenario": "Остров с маяком, поздняя осень, шторм. Ночью к причалу прибивает шхуну "
      "Марты с разбитым рулём. Связи с берегом нет, до конца шторма не уплыть."}
if kind == "stages":
    sc.update(staged=True, stages=[
        {"title": "Спасение", "desc": "Артём вытаскивает Марту из воды у причала и приводит на маяк. Она злится, что помощь пришла поздно.",
         "cond": "Марта называет своё имя и говорит, что ищет брата"},
        {"title": "Находка", "desc": "Марта находит в старом вахтенном журнале запись о ночи, когда пропал её брат: огонь в ту ночь не горел.",
         "cond": "Марта прямо спрашивает Артёма, почему маяк не горел"},
        {"title": "Признание", "desc": "Артём признаётся. В ту же минуту гаснет лампа, а в море виден огонёк чужой лодки; они вдвоём чинят свет.",
         "cond": "Лампа снова горит, и лодка проходит мимо скал"}])
if sc.get("stages") and os.environ.get("PARAS"):        # свой минимум первому этапу: PARAS=14,4 (абзацев, дописываний)
    sc["stages"][0].update(zip(("paras", "regen"), os.environ["PARAS"].split(",")))
app.active["scenario"] = Scenario.from_dict(sc)
app.story_size_var.set(i18n.story_size_choices("—")[size])
w = app._inf_widgets["num_ctx"][1]; w.delete(0, "end"); w.insert(0, os.environ.get("CTX", "8192"))
log, t0, seen = [], time.perf_counter(), ""
app._on_send()
while app._sr is not None or app.generating or app._rebuilding:
    app.update(); time.sleep(0.03)
    s = app.gen_status.cget("text")
    if s and s != seen:
        seen = s; log.append(f"{time.perf_counter() - t0:5.0f} с  {s}"); print(log[-1])
    if time.perf_counter() - t0 > limit and app._sr is not None and not app.stop_event.is_set():
        print("ЛИМИТ"); app._on_stop()
sec = time.perf_counter() - t0
text = story_run.text_of(app.history)
judge = re.findall(r'"absent": "(.*?)",\s*"done": (true|false)', app.logs_box.get("1.0", "end"), re.S)
judge = [f"{d}: {m}" for m, d in judge]
info = (f"{sec:.0f} с, частей {sum(m['role'] == 'assistant' for m in app.history)}, абзацев {len(story_run.paragraphs(text))} "
        f"(по весу {story_run.paras(text)}), слов {len(text.split())}, этап {app._stage}")
print(info); print("РЕДАКТОР/ПЛАН:", *judge, sep="\n  ")
Path(out).write_text(f"# История по частям ({kind}, размер {size})\n\n{info}\n\n" + "\n".join(log) + "\n\n"
                     + json.dumps(app._story["plan"], ensure_ascii=False, indent=1) + "\n\n" + "\n".join(judge)
                     + "\n\n---\n\n" + app.chat_box.get("1.0", "end"), encoding="utf-8")
try:
    import requests
    requests.post("http://127.0.0.1:11434/api/generate", json={"model": MODEL, "keep_alive": 0}, timeout=20)
finally:
    os._exit(0)
