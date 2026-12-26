"""
Сессия режима «Диалог» - повторяет логику приложения (gui.App._on_send /
_generate_worker / _maybe_update_digest / _fold_segment / _dyn_update /
_dyn_flush_worker) без окна. Промпты и константы берутся ИЗ ПРИЛОЖЕНИЯ
(prompt_builder, dynamic_memory, gui), поэтому стенд меряет ровно то, что
модель получает в программе.

Отличия от приложения (намеренные):
  * seed задаётся детерминированно (номер хода) - чтобы наборы параметров
    сравнивались на одинаковой «удаче»; при перезапросах seed меняется так же,
    как в приложении (новый случайный - здесь псевдослучайный от номера хода);
  * всё, что приложение пишет в Logs, здесь пишется в запись хода (attempts).
"""
import copy
import random

import dynamic_memory
import gui
import i18n
from ollama_client import parse_structured_reply
from prompt_builder import (STRUCTURED_DIALOGUE_SCHEMA, build_consolidation_messages,
                            build_segment_summary_messages, build_system_prompt,
                            digest_boundary, is_duplicate_speech, memory_header)

import model_params
from client import chat

LANG = "ru"
i18n.set_lang(LANG)


def _stats_short(r):
    s = r.get("stats") or {}
    ev, evd = s.get("eval_count") or 0, s.get("eval_duration") or 0
    pe, ped = s.get("prompt_eval_count") or 0, s.get("prompt_eval_duration") or 0
    return {
        "ttft": round(r["ttft"], 2) if r.get("ttft") is not None else None,
        "wall": round(r.get("wall") or 0, 2),
        "load_s": round((s.get("load_duration") or 0) / 1e9, 2),
        "prompt_tokens": pe,
        "prompt_s": round(ped / 1e9, 2),     # prompt_eval_count включает кэш - скорость не считаем
        "gen_tokens": ev,
        "gen_tps": round(ev / (evd / 1e9), 2) if evd else None,
        "done_reason": s.get("done_reason"),
        "stalled": r.get("stalled", False),
        "think_stalled": r.get("think_stalled", False),
        "think_s": r.get("think_s"),
        "think_chars": len(r.get("thinking") or ""),
        "error": r.get("error", ""),
        "app_timeout_risk": r.get("app_timeout_risk", False),
    }


class DialogueSession:
    def __init__(self, model, options, cfg, scene, caps=(), think_override="app"):
        """options - dict для payload["options"] (как InferenceConfig.to_options());
        cfg - настройки стенда (digest_window, digest_prompt, dyn_limit, stall);
        scene - dict с character/protagonist/environment/scenario/system_config/extra."""
        self.model = model
        self.caps = set(caps or ())
        # как App._resolve_reasoning при Reasoning «как у модели»: модель с
        # capability thinking -> think=True; без неё - пометка think из
        # model_params.json (Omega-Arsenal: False), иначе поле не отправляем
        pref = model_params.think_pref(model)
        self.think_ok = "thinking" in self.caps or pref is not None   # App._think_off_ok
        self.think = True if "thinking" in self.caps else pref
        self.think_override = think_override
        if think_override != "app":
            self.think = think_override
        self.options = dict(options)
        self.cfg = cfg
        self.character = copy.deepcopy(scene["character"])
        self.protagonist = scene["protagonist"]
        self.environment = scene["environment"]
        self.scenario = scene["scenario"]
        self.system_config = scene["system_config"]
        self.extra = scene.get("extra", "")
        self.memory_on = bool(cfg.get("memory", True)) and cfg.get("digest_window", 0) > 0
        if self.memory_on:
            dynamic_memory.set_state(self.character, "update")
        else:
            dynamic_memory.set_state(self.character, "off")
        self.history = []
        self.mem_head = ""
        self.mem_segments = []
        self.digested_upto = 0
        self.dyn_new = []
        self.chat_digest = ""
        self.hidden_log = []          # все скрытые запросы памяти (для отчёта)

    # ---------------------------------------------------- состояние (resume)
    def state(self):
        return {"history": self.history, "mem_head": self.mem_head,
                "mem_segments": self.mem_segments, "digested_upto": self.digested_upto,
                "dyn_new": self.dyn_new, "dyn_memory": self.character.dyn_memory,
                "chat_digest": self.chat_digest}

    def load_state(self, st):
        self.history = list(st.get("history") or [])
        self.mem_head = st.get("mem_head") or ""
        self.mem_segments = list(st.get("mem_segments") or [])
        self.digested_upto = int(st.get("digested_upto") or 0)
        self.dyn_new = list(st.get("dyn_new") or [])
        self.character.dyn_memory = st.get("dyn_memory") or ""
        self._render_memory()

    # ---------------------------------------------------------- промпт
    def system_prompt(self):
        return build_system_prompt(
            character=self.character, environment=self.environment,
            scenario=self.scenario, mode="dialogue", system_config=self.system_config,
            protagonist=self.protagonist, extra_details=self.extra,
            reasoning_nudge=False, structured_dialogue=True, lang=LANG)

    def _render_memory(self):
        parts = []
        if self.mem_head.strip():
            parts.append(self.mem_head.strip())
        parts.extend(s.strip() for s in self.mem_segments if s and s.strip())
        self.chat_digest = "\n\n".join(parts)
        return self.chat_digest

    def _messages(self):
        sp = self.system_prompt()
        if self.memory_on:
            if self.chat_digest.strip():
                sp = sp + "\n\n" + memory_header(LANG) + "\n" + self.chat_digest.strip()
            recent = self.history[self.digested_upto:]
        else:
            recent = list(self.history)
        return [{"role": "system", "content": sp}] + recent

    # ---------------------------------------------------------- ход
    def turn(self, action, speech, seed):
        """Ход героя + ответ персонажа (с перезапросами, как в приложении).
        -> запись хода (dict)."""
        pending = "\n".join(p for p in (f"*{action}*" if action else "", speech) if p)
        self.history.append({"role": "user", "content": pending})
        orig = self._messages()
        base_msgs = orig
        options = dict(self.options, seed=seed)
        base_options = dict(self.options)
        rng = random.Random(seed * 7919 + 13)
        attempts = []
        dup_attempt = stall_retries = think_retries = 0
        think = self.think
        dup_gaveup = False
        full = ""
        had_error = False
        while True:
            r = chat(self.model, base_msgs, options=options,
                     response_format=STRUCTURED_DIALOGUE_SCHEMA,
                     stall_timeout=self.cfg.get("stall_timeout", 30),
                     think=think, think_timeout=self.cfg.get("think_timeout", 0))
            full = r["content"]
            rec = {"kind": "reply", "raw": full, **_stats_short(r),
                   "options": {k: options.get(k) for k in ("temperature", "repeat_last_n", "seed")}}
            attempts.append(rec)
            if r["stalled"]:
                if stall_retries < gui.STALL_MAX_RETRIES:
                    stall_retries += 1
                    rec["retry"] = "stall"
                    options = {**options, "seed": rng.randint(1, 2**31 - 1)}
                    continue
                had_error = True
                break
            if r.get("think_stalled"):
                # как в приложении: новый seed, temp <= 0.8, штраф >= 1.12 / окно >= 256,
                # со 2-й попытки - без размышлений
                if think_retries < gui.THINK_MAX_RETRIES:
                    think_retries += 1
                    rec["retry"] = "think"
                    options = {**options, "seed": rng.randint(1, 2**31 - 1),
                               "temperature": min(float(options.get("temperature") or 0.8), 0.8),
                               "repeat_penalty": max(float(options.get("repeat_penalty") or 0), 1.12),
                               "repeat_last_n": max(int(options.get("repeat_last_n") or 0), 256)}
                    if think_retries >= 2 and think is not False and self.think_ok:
                        think = False
                    continue
                had_error = True
                break
            if r["error"]:
                had_error = True
                break
            if (r.get("thinking") and not (full or "").strip()
                    and think_retries < gui.THINK_MAX_RETRIES):
                # как в приложении: только размышляла и закончила ход без ответа ->
                # перезапрос сразу без размышлений
                think_retries += 1
                rec["retry"] = "empty"
                options = {**options, "seed": rng.randint(1, 2**31 - 1)}
                if think is not False and self.think_ok:
                    think = False
                continue
            _a, sp = parse_structured_reply(full)
            if sp and dup_attempt < gui.DUP_MAX_RETRIES and is_duplicate_speech(
                    sp, self.history, window=gui.DUP_WINDOW, ratio=gui.DUP_RATIO,
                    min_len=gui.DUP_MIN_LEN):
                dup_attempt += 1
                rec["retry"] = "dup"
                options = {**options,
                           "repeat_last_n": max(int(options.get("repeat_last_n") or 0), 512),
                           "temperature": min(1.2, float(options.get("temperature") or 0.7) + 0.15),
                           "seed": rng.randint(1, 2**31 - 1)}
                base_msgs = orig + [{"role": "user", "content": i18n.t("retry_dup_nudge")}]
                continue
            if sp and dup_attempt >= gui.DUP_MAX_RETRIES and is_duplicate_speech(
                    sp, self.history, window=gui.DUP_WINDOW, ratio=gui.DUP_RATIO,
                    min_len=gui.DUP_MIN_LEN):
                dup_gaveup = True
            break

        action_out, speech_out = parse_structured_reply(full) if not had_error else ("", "")
        canon = "\n".join(p for p in (f"*{action_out}*" if action_out else "", speech_out) if p)
        got = bool(canon) and not had_error
        if got:
            self.history.append({"role": "assistant", "content": canon})
        elif self.history and self.history[-1]["role"] == "user":
            self.history.pop()      # как в приложении: висячую реплику героя убираем

        memory_events = []
        folded = False
        if got and self.memory_on:
            folded, ev = self._maybe_update_digest(base_options)
            memory_events += ev
            if not folded and len(self.dyn_new) >= dynamic_memory.DYN_MIN_NEW:
                memory_events.append(self._dyn_update(base_options))
        return {"hero": pending, "action": action_out, "speech": speech_out,
                "raw": full, "got": got, "error": had_error,
                "dup_retries": dup_attempt, "dup_gaveup": dup_gaveup,
                "stall_retries": stall_retries, "think_retries": think_retries,
                "attempts": attempts,
                "memory_events": memory_events,
                "prompt_chars": sum(len(m["content"]) for m in orig)}

    # ---------------------------------------------------------- память
    def _mem_opts(self, options, num_predict):
        o = {**(options or {}), "temperature": 0.2, "num_predict": num_predict}
        o["num_ctx"] = max(int(o.get("num_ctx") or 0), gui.MEM_MIN_NUM_CTX)
        o.pop("stop", None)
        o.pop("seed", None)
        return o

    def _run_hidden(self, kind, msgs, options, response_format=None):
        r = chat(self.model, msgs, options=options, response_format=response_format,
                 stall_timeout=self.cfg.get("stall_timeout", 30),
                 think=(False if self.think_ok else None)
                 if self.think_override == "app" else self.think_override)
        text = None if r["error"] else (r["content"] or "").strip()
        ev = {"kind": kind, "result": text, **_stats_short(r)}
        self.hidden_log.append(ev)
        return text, ev

    def _fold_segment(self, seg, a, b, options):
        ta, tb = a // 2 + 1, b // 2
        names = {"hero": self.protagonist.name or "", "character": self.character.name or ""}
        msgs = build_segment_summary_messages(self._render_memory(), seg,
                                              system_prompt=self.cfg.get("digest_prompt", ""),
                                              lang=LANG, **names)
        text, ev = self._run_hidden(f"segment {ta}-{tb}", msgs, self._mem_opts(options, 500))
        ev["source"] = "\n".join(m["content"] for m in seg)       # что надо было пересказать
        events = [ev]
        got = bool((text or "").strip())
        summary = (text or "").strip() or i18n.t("mem_segment_stub", a=ta, b=tb)
        self.mem_segments.append(summary)
        if got:
            self.dyn_new.append(summary)
            del self.dyn_new[:-dynamic_memory.DYN_NEW_MAX_ITEMS]
        while len(self.mem_segments) > gui.MEM_SEGMENTS_KEEP:
            overflow = self.mem_segments[0]
            c_text, cev = self._run_hidden(
                "consolidate", build_consolidation_messages(self.mem_head, [overflow], lang=LANG, **names),
                self._mem_opts(options, 900))
            events.append(cev)
            cev["source"] = (self.mem_head + "\n\n" + overflow).strip()
            if c_text and c_text.strip():
                self.mem_head = c_text.strip()
                self.mem_segments.pop(0)
            elif len(self.mem_segments) > gui.MEM_SEGMENTS_MAX:
                self.mem_head = (self.mem_head + "\n\n" + overflow).strip()
                self.mem_segments.pop(0)
            else:
                break
        self._render_memory()
        return events

    def _maybe_update_digest(self, options):
        N = self.cfg["digest_window"]
        boundary = digest_boundary(len(self.history), N)
        if boundary <= self.digested_upto:
            return False, []
        step = max(2, N * 2)
        start, self.digested_upto = self.digested_upto, boundary
        events = []
        while start < boundary:
            end = min(start + step, boundary)
            events += self._fold_segment(list(self.history[start:end]), start, end, options)
            start = end
        return True, events

    def _dyn_update(self, options):
        if not self.dyn_new:
            return {"kind": "dyn", "status": "skip"}
        limit = dynamic_memory.clamp_limit(self.cfg.get("dyn_limit", dynamic_memory.DYN_MEMORY_LIMIT))
        ch = self.character
        mode = dynamic_memory.choose_mode(ch.dyn_memory, limit, LANG)
        msgs = dynamic_memory.build_messages(
            ch.name, self.protagonist.name or "", ch.dyn_memory, list(self.dyn_new),
            limit=limit, lang=LANG, rules=getattr(ch, "dyn_prompt", ""), mode=mode)
        msgs_new = list(self.dyn_new)
        if mode == "delta":
            schema, num_predict = dynamic_memory.DYN_DELTA_SCHEMA, 900
        else:
            schema, num_predict = dynamic_memory.DYN_SCHEMA, int(limit / 1.5) + 600
        text, ev = self._run_hidden(f"dyn {mode}", msgs, self._mem_opts(options, num_predict),
                                    response_format=schema)
        status, new = dynamic_memory.interpret_reply(text, ch.dyn_memory, limit, LANG, mode)
        if status == "changed":
            ch.dyn_memory = new
        if status != "fail":
            del self.dyn_new[:]
        ev["status"] = status
        ev["mode"] = mode
        ev["source"] = "\n\n".join(msgs_new)
        ev["dyn_after"] = ch.dyn_memory
        return ev

    def flush(self):
        """Как при сохранении диалога: свернуть недосвёрнутый хвост и обновить
        динамическую память (_dyn_flush_worker)."""
        if not self.memory_on:
            return []
        events = []
        end = len(self.history) // 2 * 2
        start = self.digested_upto
        if end > start:
            self.digested_upto = end
            step = max(2, self.cfg["digest_window"] * 2)
            while start < end:
                e = min(start + step, end)
                events += self._fold_segment(list(self.history[start:e]), start, e, self.options)
                start = e
        events.append(self._dyn_update(self.options))
        return events
