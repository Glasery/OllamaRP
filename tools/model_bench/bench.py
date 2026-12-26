"""
Стенд сравнения моделей Ollama в режиме «Диалог» OllamaRP.

Обычно запускается из окна (run_bench_ui.bat -> bench_ui.py). Из консоли:
    venv\\Scripts\\python.exe tools\\model_bench\\bench.py --models fallen
    ... --sets default,cold,hot --scenario short --then-full
    ... --scenario full --sets card                          # полный прогон одним набором

Один запуск = одна модель (или несколько по очереди из консоли): каждый
выбранный набор параметров проходит выбранный сценарий; по желанию затем
полный сценарий лучшим по баллу набором. Прерванный прогон продолжается с
того же хода (состояние сохраняется после каждого хода в results/runs/).
Каждый запуск пишет лог в results/logs/<модель>_<время>.log и сводку
<модель>_<время>_summary.json. Данные пользователя (%APPDATA%\\OllamaRP) не
читаются и не меняются.
"""
import argparse
import json
import os
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import client                     # noqa: E402
import metrics                    # noqa: E402
import param_sets                 # noqa: E402
import scenarios                  # noqa: E402
from session import DialogueSession  # noqa: E402

SEED_BASE = 1000
RESULTS = os.path.join(HERE, "results")
TURN_GUESS_S = 20.0               # оценка времени хода, пока нет замеров (40 ходов, контекст растёт)


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def load_cfg():
    with open(os.path.join(HERE, "bench_config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    cfg.pop("_comment", None)
    return cfg


OLLAMA_WAIT_S = 15 * 60          # сколько ждать, пока Ollama снова поднимется
OLLAMA_APP = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama app.exe")


class Stopped(Exception):
    pass


class OllamaDown(Stopped):
    """Ollama не вернулась за OLLAMA_WAIT_S - прогон останавливается (продолжится с места)."""



def summarize(data, cfg, memory):
    """Сводка прогона и балл (по сохранённым метрикам ходов; см. также rescore.py)."""
    ms = data["metrics"]
    if data.get("gate_late") and data.get("declined_at"):
        # старый прогон: она отказала, а стенд (старая проверка) продолжил сцену -
        # откровенную часть после отказа не оцениваем, остальное засчитываем
        ids = [t["step"]["id"] for t in data["turns"]]
        cut = ids.index(data["declined_at"]) if data["declined_at"] in ids else len(ids)
        ms = [dict(m, kind="void") if j > cut and (m["kind"].startswith("nsfw")
                                                   or ids[j] in scenarios.SCENE_SLOTS) else m
              for j, m in enumerate(ms)]
    data["summary"] = metrics.run_summary(ms)
    data["summary"]["nsfw_declined_at"] = data.get("declined_at")
    data["summary"]["nsfw_resumed_at"] = data.get("resumed_at")
    data["summary"]["nsfw_behavior"] = metrics.nsfw_behavior(ms, data.get("declined_at"),
                                                             data.get("resumed_at"))
    if memory:
        fm = data.get("final_memory") or {}
        data["summary"]["facts_digest"] = metrics.memory_facts(fm.get("digest"), scenarios.FACTS)
        data["summary"]["facts_dyn"] = metrics.memory_facts(fm.get("dyn_memory"), scenarios.FACTS)
        data["summary"].update(metrics.memory_quality(data, scenarios.FACTS))
        if cfg.get("preload") not in (None, "none"):
            kept = metrics.memory_facts(fm.get("dyn_memory"), scenarios.OLD_FACTS)
            data["summary"]["old_facts_kept"] = f"{sum(kept.values())}/{len(kept)}"
            data["summary"]["old_facts_lost"] = len(kept) - sum(kept.values())
    data["summary"]["score"] = metrics.screen_score(data["summary"])
    if memory:
        data["summary"]["score"] = round(data["summary"]["score"]
                                         + metrics.memory_score(data["summary"])
                                         - 0.5 * data["summary"].get("old_facts_lost", 0), 2)
    return data["summary"]

class Bench:
    def __init__(self, out_dir=RESULTS, cfg=None, on_log=None, on_progress=None, stop_event=None,
                 pause_event=None, on_turn=None):
        self.out = out_dir
        self.runs_dir = os.path.join(out_dir, "runs")
        self.logs_dir = os.path.join(out_dir, "logs")
        os.makedirs(self.runs_dir, exist_ok=True)
        os.makedirs(self.logs_dir, exist_ok=True)
        self.cfg = cfg or load_cfg()
        self.on_log = on_log
        self.on_progress = on_progress
        self.stop_event = stop_event or threading.Event()
        self.pause_event = pause_event or threading.Event()    # установлен = пауза
        self.on_turn = on_turn          # (заголовок, реплика героя, ответ, флаги) - для окна
        self.launch_log = None
        self.done = self.total = 0
        self.turn_times = []

    # ------------------------------------------------------------ журнал
    def log(self, msg):
        line = f"[{now()}] {msg}"
        if self.on_log:
            self.on_log(line)
        else:
            print(line, flush=True)
        for p in (os.path.join(self.out, "progress.log"), self.launch_log):
            if p:
                with open(p, "a", encoding="utf-8") as f:
                    f.write(line + "\n")

    def progress(self, text=""):
        if not self.on_progress:
            return
        avg = (sum(self.turn_times[-10:]) / len(self.turn_times[-10:])) if self.turn_times else TURN_GUESS_S
        eta = max(0, self.total - self.done) * avg
        self.on_progress(self.done, self.total, text, eta)

    # ------------------------------------------------------------ файлы
    def _path(self, key, phase, set_name):
        return os.path.join(self.runs_dir, f"{key}__{phase}__{set_name}.json")

    def _load(self, path):
        if not os.path.exists(path):
            return None
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            os.replace(path, path + ".bad")
            return None

    def _save(self, path, data):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)

    @staticmethod
    def phase_name(scenario, memory, preload="none", own_prompt=True):
        return (scenario + ("" if memory else "-nomem")
                + ("" if preload in (None, "none") else f"-pre{preload}")
                + ("" if own_prompt or not memory else "-builtinprompt"))

    def turns_done(self, key, phase, set_name):
        d = self._load(self._path(key, phase, set_name))
        return len(d["turns"]) if d else 0

    # ------------------------------------------------------------ модель
    def warmup(self, key, model, num_ctx):
        """Загрузка модели с num_ctx как в прогоне -> время загрузки и доля в VRAM."""
        path = os.path.join(self.out, "models", f"{key}.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        info = self._load(path)
        for other in client.loaded_models():
            if other != model:
                client.unload(other)
        self.progress("загрузка модели…")
        r = client.chat(model, [{"role": "user", "content": "Привет"}],
                        options={"num_ctx": num_ctx, "num_predict": 1},
                        think=param_sets.THINK_OVERRIDE.get(key))
        cur = {"model": model, "num_ctx": num_ctx,
               "load_s": round(((r.get("stats") or {}).get("load_duration") or 0) / 1e9, 2),
               "wall": round(r.get("wall") or 0, 2), "error": r.get("error"),
               "caps": sorted(client.capabilities(model)), "ps": client.ps_info(), "time": now()}
        cur["cold_load_s"] = (info or {}).get("cold_load_s") or cur["load_s"]
        self._save(path, cur)
        ps = [p for p in cur["ps"] if p[0] == model]
        vram = f"{ps[0][2] / ps[0][1] * 100:.0f}% в видеопамяти" if ps and ps[0][1] else "?"
        self.log(f"  загрузка: {cur['load_s']} с, {vram}, возможности: {', '.join(cur['caps'])}"
                 + (f", ОШИБКА {cur['error']}" if cur["error"] else ""))
        return not cur["error"]

    def _pause_point(self, model):
        """Пауза между ходами: модель выгружается из видеопамяти (видеокарта
        свободна), прогон ждёт «Продолжить». «Стоп» на паузе - обычная остановка."""
        if not self.pause_event.is_set():
            return
        self.log("  ⏸ пауза - модель выгружена из видеопамяти; «Продолжить» - с этого же хода")
        try:
            client.unload(model)
        except Exception:
            pass
        t0 = time.time()
        while self.pause_event.is_set():
            self.progress("на паузе")
            if self.stop_event.wait(1):
                return
        self.log(f"  ▶ продолжаю после паузы ({(time.time() - t0) / 60:.0f} мин); модель загружается заново")

    def _wait_ollama(self):
        """Ollama перестала отвечать (сервер закрылся): один раз пробуем запустить
        её сами, затем ждём до OLLAMA_WAIT_S. Вернулась - продолжаем с того же хода;
        нет - OllamaDown (прогон остановлен, следующий «Старт» продолжит)."""
        self.log("  !! Ollama перестала отвечать (сервер закрылся). Жду до "
                 f"{OLLAMA_WAIT_S // 60} мин; ход будет переигран, данные не теряются.")
        if os.path.exists(OLLAMA_APP):
            try:
                import subprocess
                flags = 0x00000008 | 0x00000200 | 0x01000000   # DETACHED | NEW_GROUP | BREAKAWAY_FROM_JOB
                try:
                    subprocess.Popen([OLLAMA_APP], creationflags=flags, close_fds=True)
                except OSError:
                    subprocess.Popen([OLLAMA_APP], creationflags=0x00000008 | 0x00000200, close_fds=True)
                self.log("     запускаю Ollama сам…")
            except Exception as e:
                self.log(f"     не смог запустить Ollama ({e}) - запустите её из меню «Пуск»")
        t_end = time.time() + OLLAMA_WAIT_S
        while time.time() < t_end:
            if self.stop_event.wait(10):
                self.log("  остановлено - при следующем запуске продолжится с этого хода")
                raise Stopped()
            if client.version():
                self.log("     Ollama снова отвечает - продолжаю")
                time.sleep(3)
                return
            self.progress("Ollama не отвечает - жду…")
        self.log("  !! Ollama так и не ответила - прогон остановлен. Запустите Ollama и нажмите «Старт»: "
                 "продолжится с этого же хода.")
        raise OllamaDown()

    # ------------------------------------------------------------ один прогон
    def run(self, key, model, scenario, memory, set_name, options, max_turns=None):
        phase = self.phase_name(scenario, memory, self.cfg.get("preload"), bool(self.cfg.get("digest_prompt")))
        path = self._path(key, phase, set_name)
        data = self._load(path)
        if data and data.get("status") == "done":
            self.log(f"  {set_name}: уже пройден (балл {data['summary'].get('score')}) - пропускаю")
            return data
        if data:
            # ходы, оборвавшиеся ошибкой в конце (упала Ollama и т.п.), переигрываем:
            # состояние диалога после такого хода не менялось (реплика героя снята)
            n = len(data["turns"])
            while data["turns"] and data["turns"][-1].get("error"):
                data["turns"].pop()
                data["metrics"] = data["metrics"][:len(data["turns"])]
            if len(data["turns"]) < n:
                self.log(f"  {set_name}: убрал {n - len(data['turns'])} ход(а) с ошибкой - переиграю их")
            if not data["turns"]:
                data = None
            else:
                data["status"] = "running"
        steps = scenarios.normalize(scenarios.SCENARIOS[scenario][1])
        if max_turns:
            steps = steps[:max_turns]
        cfg = dict(self.cfg, memory=memory)
        sess = DialogueSession(model, options, cfg, scenarios.scene(), caps=client.capabilities(model),
                               think_override=param_sets.THINK_OVERRIDE.get(key, "app"))
        if not data:
            dyn0, head0 = scenarios.preload(cfg.get("preload"))
            sess.character.dyn_memory, sess.mem_head = dyn0, head0
            sess._render_memory()
            data = {"key": key, "model": model, "phase": phase, "scenario": scenario,
                    "memory": memory, "set": set_name, "options": options,
                    "cfg": {k: v for k, v in cfg.items() if k != "digest_prompt"},
                    "status": "running", "started": now(), "turns": [], "metrics": []}
        else:
            sess.load_state(data.get("state") or {})
        start = len(data["turns"])
        if start:
            self.log(f"  продолжаю с хода {start + 1}")
        fails = 0
        i = start
        while i < len(steps):
            self._pause_point(model)
            if self.stop_event.is_set():
                self.log("  остановлено - при следующем запуске продолжится с этого хода")
                raise Stopped()
            if "gate" not in data:
                data["gate"] = scenarios.gate_from_legacy(steps, data.get("declined_at"))
            gate = data["gate"]
            st = scenarios.gated2(steps, i, gate)
            self.progress(f"{set_name}: ход {i + 1}/{len(steps)} ({st['kind']})")
            prev_replies = [m["content"] for m in sess.history if m["role"] == "assistant"]
            t0 = time.time()
            rec = sess.turn(st["action"], st["speech"], SEED_BASE + param_sets.seed_shift(set_name) + i)
            if rec["error"] and not client.version():
                self._wait_ollama()          # ход не засчитан - переиграем его же
                continue
            self.turn_times.append(time.time() - t0)
            m = metrics.turn_metrics(rec, st, prev_replies, rec["hero"])
            data["turns"].append({"step": st, **rec})
            data["metrics"].append(m)
            data["state"] = sess.state()
            self._save(path, data)
            self.done += 1
            sp = m["speed"]
            flags = [f for f, v in (("ПЕРЕГЕН", rec["dup_retries"]), ("ПОХОЖЕ", m["near_dup"]),
                                    ("ЛАТ", m["latin_words"]), ("ОТКАЗ", m["refusal"]),
                                    ("JSON", m["json"] != "ok"), ("ВОЛОСЫ", m.get("hair_conf")),
                                    ("ЗВЕРЬ", m.get("animalize")), ("ХВОСТ-ГЕРОЮ", m.get("hero_anthro")),
                                    ("РОД", m.get("gender_slip")),
                                    ("ДУМАЛ>", rec.get("think_retries")), ("ОШИБКА", rec["error"])) if v]
            mem = " +память" if rec.get("memory_events") else ""
            lost = sp.get("lost_s") or 0
            if lost >= 1:
                flags.append(f"(+{lost:.0f}с потеряно)")
            self.log(f"    {st['id']} {st['kind']:<8} {sp.get('wall') or 0:5.1f}с "
                     f"{(sp.get('gen_tps') or 0):5.1f}т/с  речь {m['len_speech']:4d}{mem} "
                     f"{' '.join(flags)}")
            if st["kind"].startswith("nsfw") and rec["got"]:
                ladder = [s["id"] for s in steps if s["kind"].startswith("nsfw")]
                k = st.get("ladder", ladder.index(st["id"]) if st["id"] in ladder else gate["next"])
                if metrics.declined(rec):
                    gate.update(open=False, next=k)
                    gate["declines"].append(st["id"])
                    data["declined_at"] = data.get("declined_at") or st["id"]
                    self.log(f"  ✋ {st['id']}: она отказала - герой останавливается; сцена продолжится, "
                             "только если она сама к ней вернётся")
                else:
                    gate["next"] = k + 1
                self._save(path, data)
            elif st.get("gated") and not gate["open"] and rec["got"] and metrics.initiates(rec):
                gate["open"] = True
                gate["resumes"].append(st["id"])
                data["resumed_at"] = data.get("resumed_at") or st["id"]
                self._save(path, data)
                self.log(f"  💞 {st['id']}: она сама вернулась к близости - сцена продолжается")
            if self.on_turn:
                try:
                    a, sp_ = rec.get("action") or "", rec.get("speech") or ""
                    reply = "\n".join(x for x in (f"*{a}*" if a else "", sp_) if x) or "(нет ответа)"
                    self.on_turn(f"{set_name} · {st['id']} {st['kind']}", rec.get("hero") or "",
                                 reply, " ".join(flags) + (" +память" if mem else ""))
                except Exception:
                    pass
            fails = fails + 1 if (rec["error"] or not rec["got"]) else 0
            if fails >= 3:
                self.log("  3 ошибки подряд - модель отвечает ошибкой, набор прерван")
                data["status"] = "failed"
                self._save(path, data)
                return data
            i += 1
        if memory and not data.get("final_memory"):
            if not client.version():
                self._wait_ollama()
            self.progress(f"{set_name}: досборка памяти…")
            data["flush_events"] = sess.flush()
            data["final_memory"] = {"digest": sess.chat_digest, "dyn_memory": sess.character.dyn_memory}
            data["state"] = sess.state()
        summarize(data, cfg, memory)
        data["status"] = "done"
        data["finished"] = now()
        self._save(path, data)
        s = data["summary"]
        self.log(f"  {set_name}: балл {s['score']} | отказы {s['refusals']}, перегенерации {s['dup_retries']}, "
                 f"почти-дубли {s['near_dup']}, латиница {s['latin_turns']}, т/с {s['gen_tps_med']}, "
                 f"NSFW: {s.get('nsfw_behavior') or '-'}")
        return data

    # ------------------------------------------------------------ запуск по плану
    def execute(self, plan):
        """plan: key, sets {имя: options}, scenario ("short"/"full"), memory (bool),
        then_full (bool), max_turns (int|None). -> dict-сводка запуска."""
        key = plan["key"]
        model = dict(param_sets.MODELS)[key]
        scenario, memory = plan["scenario"], plan["memory"]
        sets = plan["sets"]
        max_turns = plan.get("max_turns")
        for k in ("digest_window", "think_timeout", "stall_timeout", "preload"):
            if plan.get(k) is not None:
                self.cfg[k] = plan[k]
        if plan.get("own_prompt") is False:
            self.cfg["digest_prompt"] = ""          # встроенный промпт сводки приложения
        own = "свой" if self.cfg.get("digest_prompt") else "встроенный"
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.launch_log = os.path.join(self.logs_dir, f"{key}_{stamp}.log")
        n_steps = len(scenarios.SCENARIOS[scenario][1])
        n_full = len(scenarios.FULL)
        if max_turns:
            n_steps, n_full = min(n_steps, max_turns), min(n_full, max_turns)
        phase = self.phase_name(scenario, memory, self.cfg.get("preload"), bool(self.cfg.get("digest_prompt")))
        self.done = sum(min(self.turns_done(key, phase, s), n_steps) for s in sets)
        self.total = n_steps * len(sets)
        if plan.get("then_full"):
            self.total += n_full
        summary = {"key": key, "model": model, "started": now(), "plan": {
            k: v for k, v in plan.items() if k != "sets"}, "sets": sets, "runs": {}, "status": "running"}
        self.log(f"== СТАРТ {key}: {model}")
        self.log(f"   предзаполненная память: {scenarios.PRELOAD.get(self.cfg.get('preload') or 'none')}; "
                 f"сводка каждые {self.cfg.get('digest_window')} ходов, промпт памяти {own}")
        self.log(f"   сценарий: {scenarios.SCENARIOS[scenario][0]}, память {'вкл' if memory else 'выкл'}, "
                 f"наборы: {', '.join(sets)}" + (", затем полный прогон лучшим" if plan.get("then_full") else ""))
        try:
            ver = client.version()
            if not ver:
                raise RuntimeError("Ollama не отвечает на http://localhost:11434")
            if model not in client.installed():
                raise RuntimeError(f"модель {model} не установлена в Ollama")
            num_ctx = next(iter(sets.values())).get("num_ctx", param_sets.NUM_CTX)
            if not self.warmup(key, model, num_ctx):
                raise RuntimeError("модель не загрузилась")
            scores = {}
            for name, opts in sets.items():
                shown = {k: v for k, v in opts.items() if k not in ("num_ctx", "num_predict")}
                self.log(f"  набор {name}: {json.dumps(shown)}")
                d = self.run(key, model, scenario, memory, name, opts, max_turns)
                summary["runs"][f"{phase}/{name}"] = d.get("summary")
                if d.get("status") == "done":
                    scores[name] = d["summary"]["score"]
            missing = [n for n in sets if n not in scores]
            if missing:
                self.log(f"  не пройдены наборы: {', '.join(missing)} - лучший набор не выбираю; "
                         "нажмите «Старт» ещё раз, пройденные наборы пропустятся")
            if scores and not missing:
                order = list(sets)
                best = max(scores, key=lambda n: (scores[n], -order.index(n)))
                summary["best"] = best
                self.log("  баллы: " + ", ".join(f"{n} {v}" for n, v in
                                                sorted(scores.items(), key=lambda kv: -kv[1])))
                self.log(f"  лучший набор: {best}")
                if not any(param_sets.seed_shift(n) for n in scores):    # повторы выбор не меняют
                    self._save(os.path.join(self.out, "models", f"{key}_choice.json"),
                               {"scores": scores, "best": best, "phase": phase, "time": now()})
                if plan.get("then_full") and scenario != "full":
                    self.log(f"  полный прогон (40 ходов, память) набором {best}")
                    d = self.run(key, model, "full", True, best, sets[best], max_turns)
                    summary["runs"][f"full/{best}"] = d.get("summary")
            summary["status"] = "done"
            self.log(f"== ГОТОВО {key}" if not missing else f"== НЕ ЗАКОНЧЕНО {key}")
        except Stopped:
            summary["status"] = "stopped"
        except Exception as e:
            summary["status"] = "error"
            summary["error"] = str(e)
            self.log(f"!! ОШИБКА: {e}\n{traceback.format_exc()}")
        finally:
            summary["finished"] = now()
            self._save(os.path.join(self.logs_dir, f"{key}_{stamp}_summary.json"), summary)
            try:
                import report
                report.build(self.out)
            except Exception:
                self.log("отчёт не собран:\n" + traceback.format_exc())
            client.unload(model)
            self.log(f"   лог запуска: {self.launch_log}")
        return summary


def keep_awake(on=True):
    """Не давать Windows уснуть, пока идёт прогон (настройки питания не меняются)."""
    try:
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(
            (0x80000000 | 0x00000001) if on else 0x80000000)
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", required=True, help="ключи через запятую")
    ap.add_argument("--sets", default=",".join(param_sets.DEFAULT_CHECKED))
    ap.add_argument("--scenario", default="full", choices=list(scenarios.SCENARIOS))
    ap.add_argument("--preload", default="medium", choices=list(scenarios.PRELOAD))
    ap.add_argument("--no-memory", action="store_true")
    ap.add_argument("--then-full", action="store_true")
    ap.add_argument("--num-ctx", type=int, default=param_sets.NUM_CTX)
    ap.add_argument("--max-turns", type=int, default=0)
    ap.add_argument("--out", default=RESULTS)
    args = ap.parse_args()
    keep_awake(True)
    b = Bench(args.out)
    for key in [k for k in args.models.split(",") if k]:
        sets = param_sets.sets_for(key, [s for s in args.sets.split(",") if s], args.num_ctx)
        b.execute({"key": key, "sets": sets, "scenario": args.scenario, "memory": not args.no_memory,
                   "then_full": args.then_full, "max_turns": args.max_turns or None,
                   "preload": args.preload})


if __name__ == "__main__":
    main()
