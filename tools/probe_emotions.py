"""Эмотикон по эмоции реплики: живое окно + поддельный сервер Ollama (без видеокарты)."""
import sys, os
SP = os.path.dirname(os.path.abspath(__file__))
src = open(SP + "/probe_group.py", encoding="utf-8").read().split("# ---------- 1) проверка состава ----------")[0]
OLD = "        if TK_ in props:\n"
assert src.count(OLD) == 1
src = src.replace(OLD, '''        if "emotion" in props:
            EMO.append({"model": p["model"], "options": p.get("options"), "user": user, "at": len(REQS), "hid": len(HIDDEN)})
            time.sleep(EMO_CFG["delay"])
            if EMO_CFG["fail"]:
                self.send_response(500); self.send_header("Content-Length", "0"); self.end_headers(); return
            self._chunks([{"message": {"content": json.dumps({"emotion": EMO_CFG["say"]}, ensure_ascii=False)}, "done": False}, {"done": True}]); return
        if set(props) == {"action", "speech"}:
            DLG.append(p); n_ = len(DLG)
            self._chunks([{"message": {"content": json.dumps({"action": f"ждёт {n_}", "speech": f"Ответ номер {n_}, " + "абвгдежзиклмн"[n_ % 13] * 9 + "."}, ensure_ascii=False)}, "done": False}, {"done": True}]); return
''' + OLD)
EMO, DLG, EMO_CFG = [], [], {"say": "злость", "delay": 0.0, "fail": False}
exec(src)
import i18n, emotions
from PIL import Image

names = []
for k in range(4):
    im = Image.new("RGBA", (60, 120), (0, 0, 0, 0)); im.paste((60 * k, 90, 200, 255), (15, 20, 45, 120))
    f = tmp / f"src{k}.png"; im.save(f); names.append(st.import_emote(str(f)))
for c, fs in ((KS, names), (LA, names)):
    c.emotes = list(fs)
KS.emote_tags = {names[1]: "anger", names[2]: "joy"}      # 0 и 3 не подписаны
st.upsert_character(KS); st.upsert_character(LA)
shown = lambda b: names[app._emote_idx.get(b, 0) % 4]
emo_idle = lambda: app._emo_thread is None or not app._emo_thread.is_alive()
chk = lambda a, on: (W(a).select() if on else W(a).deselect())
chk("show_emotes", True); app._emotes_mode = "all"; app._sync_emotes_ui()

# 1) «Диалог»
app._on_mode_change("dialogue"); app.active["character"] = KS; app._refresh_active_label(); chk("structured_dialogue", True)
def say(text):
    n = len(DLG); app.reply_box.delete("1.0", "end"); app.reply_box.insert("1.0", text); app._on_send()
    ok = pump(lambda: len(DLG) > n and not app.generating and emo_idle(), 400); pump(None, 5); return ok
say("Ты опоздала!")
check("злая реплика -> злая картинка", len(EMO) == 1 and shown("character") == names[1], (len(EMO), shown("character")))
check("в запросе реплика и слова собеседника", "Ответ номер 1" in EMO[0]["user"] and "Ты опоздала" in EMO[0]["user"], EMO[0]["user"])
check("размер контекста как у реплики", (EMO[0]["options"] or {}).get("num_ctx") == (DLG[0].get("options") or {}).get("num_ctx"), EMO[0]["options"])
check("в запросе реплики слова «эмоция» нет", "emotion" not in json.dumps(DLG[0], ensure_ascii=False))
EMO_CFG["say"] = "радость"; say("Прости."); check("радость -> радостная", shown("character") == names[2])
EMO_CFG["say"] = "страх"; say("Тихо!"); check("нет подходящей -> неподписанная", shown("character") == names[3])
EMO_CFG["fail"] = True; say("Ещё."); check("сбой запроса: картинка прежняя, диалог жив", shown("character") == names[3] and len(app.history) == 8, (shown("character"), len(app.history)))
EMO_CFG.update(fail=False, delay=1.0, say="злость")
n = len(DLG); app.reply_box.insert("1.0", "Быстро."); app._on_send()
pump(lambda: len(DLG) > n and not app.generating, 200)
check("пока эмоция определяется, «Отправить» доступна", not emo_idle() and str(app.send_btn.cget("state")) == "normal")
pump(emo_idle, 100); pump(None, 5); check("эмоция догнала", shown("character") == names[1]); EMO_CFG["delay"] = 0.0

# 2) выключатели
chk("emote_emotions", False); n = len(EMO); i0 = app._emote_idx["character"]; say("Раз.")
check("галка выключена: запросов нет, картинка по кругу", len(EMO) == n and app._emote_idx["character"] == i0 + 1)
chk("emote_emotions", True); app._emotes_mode = "hidden"; say("Два."); check("эмотиконы скрыты: запросов нет", len(EMO) == n)
app._emotes_mode = "all"; KS.emote_tags = {}; say("Три."); check("подписей нет: запросов нет", len(EMO) == n)
KS.emote_tags = {names[1]: "anger", names[2]: "joy"}

# 3) память собирается после эмоции
# Сразу после включения «каждый ход» память отстаёт на много сводок и догоняется
# ПЕРЕД репликой (так задумано) - поэтому сначала даём ей догнать, а порядок
# проверяем на обычном ходе: эмоция, потом сборка памяти в фоне.
quiet_idle = lambda: not app.generating and (app._q_thread is None or not app._q_thread.is_alive())
setw("digest_window", "1"); say("Четыре."); pump(quiet_idle, 600); pump(None, 10)
HIDDEN.clear(); n = len(EMO); say("Пять."); pump(quiet_idle, 600); pump(None, 10)
check("запрос эмоции - раньше запроса памяти", "seg" in HIDDEN and len(EMO) == n + 1 and EMO[n]["hid"] == 0, (HIDDEN, [e["hid"] for e in EMO[n:]]))
setw("digest_window", "0")

# 4) «Группа»: подписи только у Ксаны
app._on_clear_all(); app._on_mode_change("group"); app.active.update(character=KS, character2=LA); app._refresh_active_label()
REQS.clear(); EMO.clear(); PLAN.clear(); PLAN.update({"Ксана": ["Лайрис"], "Лайрис": ["Ксана"]}); EMO_CFG["say"] = "радость"
app._group_turns_var.set("6"); app._on_group_auto(); pump(lambda: idle() and len(REQS) >= 6 and emo_idle(), 900); pump(None, 5)
check("«Группа»: эмоция только у подписанной", len(REQS) == 6 and len(EMO) == 3 and all("сказал Ксана" in e["user"].split("Реплика персонажа:")[1] for e in EMO), (len(REQS), len(EMO)))
check("«Группа»: у Ксаны радостная, у Лайрис по кругу", shown("character") == names[2] and app._emote_idx.get("character2", 0) >= 3, app._emote_idx)

# 5) форма персонажа: подписать, снять, сохранить
dlg = preset_ui.PresetEditDialog(app, "character", KS, store=st); pump(None, 5)
check("в форме подписи видны", dlg._emotes.tags == KS.emote_tags)
dlg._emotes._set_tag(names[0], "грусть"); dlg._emotes._set_tag(names[2], "—"); dlg._emotes.remove(names[1]); dlg._save()
check("форма сохранила подписи", dlg.result.emote_tags == {names[0]: "sadness"} and dlg.result.id == KS.id, dlg.result.emote_tags)
dlg = preset_ui.PresetEditDialog(app, "protagonist", app.active["protagonist"], store=st); pump(None, 3)
check("у героя подписей нет", dlg._emotes.tags is None); dlg._save()

print("\nисключений Tk:", len(TK), TK[:2])
print("ИТОГ: багов:", len(BUGS), BUGS)
try: app._on_close()
except Exception: pass
