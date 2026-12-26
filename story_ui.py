"""
«История» по частям: цепочка запросов в окне (логика и промпты - story_run.py).

Один заход («Сгенерировать» / «Продолжить историю») = цепочка:
  [план, если этапов нет] -> часть -> [редактор] -> часть -> … -> конец / пауза.
Часть пишет обычный App._generate_worker (все его перезапросы работают), в
history она ложится парой «продолжай» + текст; план и редактор - скрытые
запросы (App._run_hidden). Старые части сворачиваются тем же пересказом, что
и раньше (_start_story_recap), когда дословный текст занял треть контекста.

self._story - что пережило заход (сохраняется в диалоге): план, начало, объём;
self._stage - текущий этап (общий с «Диалогом» индикатор «Этап i/n»);
self._sr - идущая цепочка (None - не идёт). generating=True всю цепочку.
"""
import copy
import threading

import i18n
import scenario_stages
import story_run
import wardrobe
from i18n import t
from prompt_builder import build_system_prompt, estimate_tokens, memory_block


class StoryRunMixin:
    # ------------------------------------------------------ состояние ----
    def _story_size_idx(self) -> int:
        choices = i18n.story_size_choices("—")
        v = self.story_size_var.get()
        return choices.index(v) if v in choices else 0

    def _stage_scn(self):
        """Сценарий, по этапам которого сейчас идём: в «Истории» план модели
        (если он есть) заменяет этапы пресета."""
        scn = self.active.get("scenario")
        plan = self._story["plan"] if self.mode_value == "story" else None
        if not plan:
            return scn
        c = copy.copy(scn) if scn is not None else self._active_or_empty("scenario")
        c = copy.copy(c)
        c.staged, c.stage_mode, c.stages = True, "append", plan["stages"]
        return c

    def _story_parts_on(self) -> bool:
        """Этот заход - по частям?"""
        scn = self._stage_scn()
        left = scenario_stages.active(scn) and not self._stage.get("done")
        return story_run.wanted(bool(self._story_parts_var.get()), self._story_size_idx(), left)

    def _story_flat_scn(self, scn):
        """Сценарий для системного промпта «Истории»: без разметки этапов для диалога.
        По частям - исходная ситуация (этап называет задание части); одним
        запросом - сразу весь список событий."""
        if scn is None:
            return None
        c = copy.copy(scn)
        plan = self._story["plan"]
        if self._sr is not None:
            if plan and plan["background"] and not self._story_continues():
                c.base_scenario = plan["background"]     # сценарий целиком выдал бы финал
        elif scenario_stages.active(scn):
            c.base_scenario = "\n".join(x for x in (
                scn.base_scenario, story_run.plan_lines(scn, i18n.get_lang())) if x)
        c.staged = False
        return c

    def _story_continues(self) -> bool:
        """План составлен на ПРОДОЛЖЕНИЕ уже написанного рассказа."""
        return bool(self._story.get("begin"))

    # ------------------------------------------------------- цепочка ----
    def _story_cancel(self):
        """Ушли из «Истории» / сменили сценарий: цепочка дальше не идёт."""
        if self._sr is not None:
            self._sr = None
            if self.stop_event is not None:
                self.stop_event.set()

    def _story_begin(self, model, inf, think, nudge):
        """Нажали «Сгенерировать» / «Продолжить» и писать надо по частям."""
        lang = i18n.get_lang()
        note = self.story_input.get("1.0", "end").strip()
        if self._stage.get("done") or self._story["begin"] is None:
            # новый рассказ или новое продолжение законченного
            fresh = self._stage.get("done")
            self._story = {**story_run.blank(), "begin": len(self.history)}
            self._stage = {**scenario_stages.blank_state(),
                           "idx": 0 if fresh else self._stage.get("idx", 0), "start": len(self.history)}
            if fresh:                                   # этапы пресета уже пройдены - нужен план
                self._story["need_plan"] = True
        if note:
            self._story["note"] = note
        opts = inf.to_options()
        auto_np = not (isinstance(opts.get("num_predict"), int) and opts["num_predict"] > 0)
        if auto_np:
            opts["num_predict"] = story_run.PART_TOKENS
        self._story_run_id = getattr(self, "_story_run_id", 0) + 1
        self._sr = {"id": self._story_run_id, "model": model, "inf": inf, "opts": opts, "think": think,
                    "nudge": nudge, "lang": lang, "auto_np": auto_np, "note": note, "ok": False, "any": False, "fails": 0,
                    "skip": False, "verdict": None, "status": ""}
        if self._stage.get("paused"):                   # после паузы даём этапу ещё пару частей
            self._stage = {**self._stage, "paused": False}
            scn = self._stage_scn()
            again = scn.stages[self._stage["idx"]]["regen"] if scenario_stages.active(scn) else None
            self._story["grace"] = scenario_stages.replies_since(
                self.history, self._stage["start"]) + max(1, 2 if again is None else again)
        sp = self._story_system()
        preview = [{"role": "system", "content": sp}, {"role": "user", "content": note or "-" * 1200}]
        if self._preflight_context(preview, inf, opts, allow_compress=False) == "cancel":
            self._sr = None
            return
        self.stop_event = threading.Event()
        self.story_input.delete("1.0", "end")
        self.chat_box.see("end")
        self._append_chat(f"\n[{t('note_prefix')}: {note}]\n" if note else
                          f"\n{t('story_cont_marker' if self.history else 'story_gen_marker')}\n")
        self._story_step()

    def _story_system(self) -> str:
        sr = self._sr
        return build_system_prompt(
            characters=list(self.story_characters),
            scenario=self._story_flat_scn(self._active_or_empty("scenario")),
            mode="story", story_part=True,
            system_config=self._active_or_empty("system_config"),
            protagonist=self._active_or_empty("protagonist"),
            story_details=self.story_details_box.get("1.0", "end").strip(),
            reasoning_nudge=sr["nudge"], lang=sr["lang"])

    def _story_ctx(self) -> int:
        return int(self._sr["opts"].get("num_ctx") or 4096)

    def _story_messages(self, task: str, reply: int = 0) -> list:
        """Сцена + пересказ старого + дословный хвост + задание."""
        sp = self._story_system()
        if self.story_recap.strip():
            sp += memory_block(self.story_recap, self._sr["lang"])
        room = self._story_ctx() * 0.95 - (reply or self._sr["opts"]["num_predict"]) - estimate_tokens(
            [{"content": sp}, {"content": task}])
        raw = self.history[self.story_recap_upto:]
        total = max(1, estimate_tokens(raw))
        chars = sum(len(m.get("content") or "") for m in raw)
        if raw and total > room:
            raw = story_run.fit_raw(raw, int(chars * max(0.1, room / total)))
        return ([{"role": "system", "content": sp}]
                + [{"role": m["role"], "content": m["content"]} for m in raw]
                + [{"role": "user", "content": task}])

    def _story_step(self):
        """(главный поток) Следующий шаг цепочки."""
        sr = self._sr
        if sr is None:
            return
        if self.stop_event.is_set():
            self._story_end(t("stopped_by_user"), chat=True)
            return
        # дословного текста накопилось много - сначала пересказ старых частей
        raw = self.history[self.story_recap_upto:]
        if len(raw) > 2 and estimate_tokens(raw) > story_run.RAW_FRACTION * self._story_ctx():
            keep = 2 if len(raw) > 4 else 1
            self._set_generating(False)
            self._start_story_recap(sr["model"], sr["inf"], keep_turns=keep)
            if self._rebuilding:
                return                                  # дальше - из __STORY_RECAP_DONE__
        scn = self._stage_scn()
        if self._story["need_plan"] or not scenario_stages.active(scn):
            self._story_plan()
            return
        self._story_part(scn)

    def _story_hidden(self, kind, msgs, options, schema, status):
        """Скрытый запрос цепочки; ответ придёт в _story_hidden_done."""
        sr = self._sr
        self._set_generating(True)
        self.gen_status.configure(text=status)
        stop, rid = self.stop_event, sr["id"]

        def work():
            txt = self._run_hidden(sr["model"], msgs, options, sr["inf"].keep_alive or None,
                                   t(f"log_story_{kind}_req"), t(f"log_story_{kind}_resp"),
                                   stop_event=stop, response_format=schema)
            self.token_queue.put(("__STORY_HIDDEN__", rid, kind, txt, stop.is_set()))
        threading.Thread(target=work, daemon=True).start()

    def _story_hidden_done(self, rid, kind, txt, stopped):
        self._set_generating(False)
        sr = self._sr
        if sr is None or sr["id"] != rid:
            return
        if stopped:
            self._story_end(t("stopped_by_user"), chat=True)
            return
        if kind == "plan":
            if txt is None:                             # Ollama не ответила - без плана не начинаем
                self._story_end(t("story_net_err"), chat=True)
                return
            n = story_run.SIZE_STAGES[self._story_size_idx()] or 5
            self._story["plan"] = story_run.parse_plan(txt, n, sr["lang"])
            self._story["need_plan"] = False
            self._stage = {**scenario_stages.blank_state(), "start": len(self.history)}
            sr["skip"] = False
            self._stage_refresh()
            self._story_step()
            return
        verdict, self._story["missing"] = story_run.parse_judge(txt)
        self._story_decide(verdict)

    def _story_plan(self):
        sr = self._sr
        n = story_run.SIZE_STAGES[self._story_size_idx()] or 5
        going = bool(self.history)
        opts = wardrobe.options(sr["opts"], 2200)
        opts["temperature"] = 0.7
        self._story_hidden("plan", self._story_messages(story_run.plan_prompt(
            n, going=going, note=self._story["note"], lang=sr["lang"])), opts,
            story_run.plan_schema(n), t("st_story_plan"))

    def _story_numbers(self, scn):
        """-> (частей на этапе, абзацев на этапе, цель этапа story_run.goal, всего, написано)."""
        st, begin = self._stage, self._story["begin"] or 0
        size = self._story_size_idx()
        total = story_run.total_paras(size, scn.stages)
        before = story_run.paras(story_run.text_of(self.history, begin, max(begin, st["start"])))
        done = story_run.paras(story_run.text_of(self.history, st["start"]))
        g = story_run.goal(scn.stages, st["idx"], size, before)
        return (scenario_stages.replies_since(self.history, st["start"]), done, g, total, before + done)

    def _story_part(self, scn):
        sr = self._sr
        self._stage_fix()
        idx = self._stage["idx"]
        parts, done, g, total, written = self._story_numbers(scn)
        task = story_run.part_prompt(
            scn.stages, idx, parts, done, g,
            first=not any(m.get("role") == "assistant" for m in self.history),
            note=self._story["note"], missing=self._story["missing"], verdict=sr["verdict"], lang=sr["lang"])
        opts = dict(sr["opts"])
        if sr["auto_np"]:
            opts["num_predict"] = story_run.part_tokens(story_run.part_size(g, done, parts))
        msgs = self._story_messages(task, opts["num_predict"])
        # в историю - короткое «продолжай» (или указание автора), а не служебное задание
        said = sr["note"] or (t("continue_story") if self.history else t("write_story"))
        sr["note"] = ""
        self.history.append({"role": "user", "content": said})
        self._update_send_btn_label()
        sr["ok"] = False
        sr["status"] = t("st_story_part", i=idx + 1, n=len(scn.stages), p=parts + 1, w=written, total=total)
        inf = sr["inf"]
        self._emo_blocks = frozenset()
        if sr["any"] and not self.chat_box.get("end-3c", "end-1c").endswith("\n\n"):
            self._append_chat("\n")                     # между частями - обычный абзацный отступ
        self._set_generating(True)
        self.gen_status.configure(text=sr["status"])
        self._stage_refresh()
        threading.Thread(
            target=self._generate_worker,
            args=(sr["model"], msgs, self.stop_event, opts, sr["think"],
                  inf.keep_alive or None, None, False, 0, "", "", inf.stall_seconds(), "", None),
            kwargs={"think_timeout": inf.think_seconds()}, daemon=True).start()

    def _story_part_ok(self):
        """(__REPLY_OK__) Часть записана в history и показана: убрать служебное и повторы."""
        sr = self._sr
        if sr is None or not self.history or self.history[-1].get("role") != "assistant":
            return
        raw = self.history[-1]["content"]
        scn = self._stage_scn()
        last = scenario_stages.active(scn) and self._stage["idx"] >= len(scn.stages) - 1
        text = story_run.clean_part(raw, story_run.text_of(self.history, 0, -1), last)
        if text != raw:
            tb = self.chat_box
            tail, shown = tb.get("1.0", "end-1c"), raw.strip()
            if tail.rstrip().endswith(shown):           # на экране ровно этот текст в конце
                cut = len(tail) - len(tail.rstrip()) + len(shown)
                tb.configure(state="normal")
                tb.delete(f"end-{cut + 1}c", "end-1c")
                tb.configure(state="disabled")
                self._append_chat(text)
        if text:
            self.history[-1]["content"] = text
            sr["fails"] = 0
        else:                                           # сплошной повтор - этой части не было
            del self.history[-2:]
            sr["fails"] += 1
        sr["ok"] = sr["any"] = True

    def _story_after_part(self):
        """(__DONE__) Часть закончена: редактор или следующий шаг."""
        sr = self._sr
        if sr is None:
            return
        self._stage_refresh()
        self._update_send_btn_label()
        if not sr["ok"]:                                # «Стоп» или ошибка - уже показаны в чате
            self._story_end("")
            return
        if sr["fails"] >= story_run.MAX_FAILS:
            self._story_end(t("story_repeat_err"), chat=True)
            return
        scn = self._stage_scn()
        if not scenario_stages.active(scn):             # сценарий сменили на ходу
            self._story_end("")
            return
        self._stage_fix()
        if sr["skip"]:                                  # нажали «Дальше ▶»
            sr["skip"] = False
            self._story_go("finish" if self._stage["idx"] >= len(scn.stages) - 1 else "advance", scn)
            return
        idx = self._stage["idx"]
        if not scn.stages[idx]["check"]:
            parts, _done, g, _total, _w = self._story_numbers(scn)
            self._story_decide(story_run.unchecked(parts, g))
            return
        self._story_hidden(
            "judge", story_run.judge_messages(
                scn.stages[idx], story_run.text_of(self.history, self._stage["start"]),
                idx >= len(scn.stages) - 1, sr["lang"], max_chars=int(self._story_ctx() * 1.6)),
            wardrobe.options(sr["opts"], 260), story_run.JUDGE_SCHEMA, t("st_story_judge"))

    def _story_decide(self, verdict):
        scn = self._stage_scn()
        if not scenario_stages.active(scn):
            self._story_end("")
            return
        self._stage_fix()
        self._sr["verdict"] = verdict
        idx = self._stage["idx"]
        parts, done, g, _total, _w = self._story_numbers(scn)
        what = ("finish" if idx >= len(scn.stages) - 1 else "advance") if self._sr["skip"] else \
            story_run.decide(verdict, parts, done, g, idx >= len(scn.stages) - 1,
                             scn.stages[idx]["on_max"], self._story["grace"])
        self._sr["skip"] = False
        self._story_go(what, scn)

    def _story_go(self, what, scn):
        if what in ("advance", "finish"):
            self._stage = scenario_stages.advance(self._stage, len(self.history), len(scn.stages))
            self._story["missing"], self._story["grace"] = "", 0
            self._sr["verdict"] = None
            self._stage_refresh()
            if what == "finish":
                self._story["note"] = ""
                self._story_end(t("st_story_done"))
                return
        elif what == "pause":
            self._stage = {**self._stage, "paused": True}
            self._stage_refresh()
            _p, done, g, _total, _w = self._story_numbers(scn)
            why = [self._story["missing"]] if self._story["missing"] else []
            if done < g["need"]:
                why.append(t("story_few_paras", n=done, need=g["need"]))
            self._story_end(t("story_pause", what="; ".join(w.rstrip(".") for w in why) or "…"), chat=True)
            return
        self._story_step()

    def _story_end(self, note: str, chat: bool = False):
        self._sr = None
        self._set_generating(False)
        self._update_send_btn_label()
        self._stage_refresh()
        if note and chat:
            self._append_chat(f"\n{note}\n")
        elif note:
            self.gen_status.configure(text=note)
