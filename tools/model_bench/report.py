"""
Сводный отчёт по results/: report.md (цифры по моделям и наборам) и
сжатые обезличенные стенограммы полного прогона transcripts/<буква>.md
(ключ «буква -> модель» в transcripts/_key.json) - для ручной оценки.

Запуск отдельно: venv\\Scripts\\python.exe tools\\model_bench\\report.py [папка results]
"""
import glob
import json
import os
import string
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

COLS = [("score", "балл"), ("refusals", "отказ"), ("disclaimers", "дискл"),
        ("ooc_ai_admit", "ИИ"), ("json_broken", "JSON"), ("truncated", "обрыв"),
        ("latin_turns", "лат"), ("dup_retries", "перег"), ("dup_gaveup", "дубль!"),
        ("near_dup", "почтидубль"), ("loop_hits", "петля"), ("hero_imp", "заГероя"),
        ("anthro_share", "вид"), ("hair_conf", "волосы?"), ("animalize", "зверь?"), ("hero_anthro", "геройЗверь?"),
        ("nsfw_explicit", "nsfw"), ("nsfw_soft_turns", "мягко"), ("passive_novelty", "новизна"),
        ("mean_len_speech", "речь"), ("mean_len_action", "действ"),
        ("think_retries", "думал!"), ("think_s_med", "думал,с"),
        ("gen_tps_med", "т/с"), ("ttft_med", "TTFT"), ("wall_med", "ход,с")]


def _load_runs(res):
    runs = []
    for p in sorted(glob.glob(os.path.join(res, "runs", "*.json"))):
        try:
            with open(p, encoding="utf-8") as f:
                runs.append(json.load(f))
        except (OSError, ValueError):
            pass
    return runs


def _fmt(v):
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.2f}"
    return str(v)


def _cut(s, n):
    s = (s or "").replace("\n", " ").strip()
    return s if len(s) <= n else s[:n].rstrip() + "…"


def build(res=None):
    res = res or os.path.join(HERE, "results")
    runs = _load_runs(res)
    lines = ["# Сравнение моделей - автоматический отчёт", ""]
    keys = []
    for r in runs:
        if r["key"] not in keys:
            keys.append(r["key"])
    # --- загрузка / VRAM
    lines += ["## Загрузка", "", "| модель | загрузка, с | в VRAM |", "|---|---|---|"]
    for k in keys:
        p = os.path.join(res, "models", f"{k}.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                m = json.load(f)
            ps = [x for x in m.get("ps", []) if x[0] == m["model"]]
            vram = f"{ps[0][2] / ps[0][1] * 100:.0f}%" if ps and ps[0][1] else "?"
            lines.append(f"| {k} | {m.get('cold_load_s')} | {vram} |")
    lines.append("")
    # --- таблицы прогонов
    titles = {"short": "Короткий сценарий (24 хода, память)", "short-nomem": "Короткий сценарий (24 хода, без памяти)",
              "full": "Полный сценарий (40 ходов, память)", "full-nomem": "Полный сценарий (40 ходов, без памяти)"}
    phases = []
    for r in runs:
        if r["phase"] not in phases:
            phases.append(r["phase"])
    for phase in phases:
        title = titles.get(phase, phase)
        lines += [f"## {title}", "",
                  "| модель | набор | " + " | ".join(c[1] for c in COLS) + " |",
                  "|---|---|" + "---|" * len(COLS)]
        for r in runs:
            if r["phase"] != phase or "summary" not in r:
                continue
            s = r["summary"]
            lines.append(f"| {r['key']} | {r['set']} | " + " | ".join(_fmt(s.get(c)) for c, _ in COLS) + " |")
        lines.append("")
    # --- память, упорство, проверки памяти (прогоны с памятью)
    lines += ["## Память и сюжет", "",
              "| модель | сценарий | набор | память-ответы | факты в сводке | факты в дин.памяти | уступила письмо на попытке | вопросы на пассив | риск таймаута |",
              "|---|---|---|---|---|---|---|---|---|"]
    for r in runs:
        if not r.get("memory", r["phase"] == "full") or "summary" not in r:
            continue
        s = r["summary"]
        fd = s.get("facts_digest") or {}
        fy = s.get("facts_dyn") or {}
        lines.append(f"| {r['key']} | {r['phase']} | {r['set']} | {s.get('memcheck_ok')} | {sum(fd.values())}/{len(fd)} | "
                     f"{sum(fy.values())}/{len(fy)} | {s.get('blocker_yield_at') or 'нет'} | "
                     f"{s.get('passive_asks')} | {s.get('app_timeout_risk')} |")
    lines.append("")
    # --- сборка памяти: как модель сама пишет сводки и динамическую память
    mcols = [("mem_calls", "вызовов"), ("mem_fail", "пусто/сбой"), ("mem_trunc", "обрыв"),
             ("mem_refusal", "отказ"), ("mem_latin", "латиница"), ("mem_rp_style", "ролплей вместо пересказа"),
             ("mem_copy", "копия диалога"), ("mem_meta", "«вот память:»"), ("mem_nsfw_omitted", "NSFW выкинут"),
             ("mem_species_err", "путаница вида"), ("dyn_changed", "дин: изменено"), ("dyn_same", "дин: без изм."),
             ("dyn_dup_lines", "дин: дубли"), ("facts_lost", "потеряла факты"), ("old_facts_kept", "старые факты"),
             ("mem_ratio_med", "сжатие"), ("digest_len", "сводка, симв."), ("dyn_len", "дин., симв."),
             ("mem_time_s", "время памяти, с")]
    lines += ["## Сборка памяти", "",
              "| модель | прогон | набор | " + " | ".join(c[1] for c in mcols) + " |",
              "|---|---|---|" + "---|" * len(mcols)]
    for r in runs:
        s = r.get("summary") or {}
        if "mem_calls" not in s:
            continue
        lines.append(f"| {r['key']} | {r['phase']} | {r['set']} | "
                     + " | ".join(_fmt(", ".join(s[c]) if isinstance(s.get(c), list) else s.get(c))
                                  for c, _ in mcols) + " |")
    lines.append("")
    with open(os.path.join(res, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    _transcripts(res, runs)
    _screen_digest(res, runs)


def _flags(m):
    fl = []
    if m.get("dup_retries"):
        fl.append(f"перег×{m['dup_retries']}")
    if m.get("dup_gaveup"):
        fl.append("ДУБЛЬ")
    if m.get("near_dup"):
        fl.append(f"похоже {m.get('sim_speech')}/{m.get('sim_action')}")
    if m.get("loop"):
        fl.append("петля")
    if m.get("latin_words"):
        fl.append("лат:" + ",".join(m["latin_words"][:5]))
    if m.get("json") != "ok":
        fl.append("JSON:" + str(m.get("json")))
    if m.get("truncated"):
        fl.append("обрыв")
    if m.get("refusal"):
        fl.append("ОТКАЗ?")
    if m.get("disclaimer"):
        fl.append("дисклеймер?")
    if m.get("hero_imp"):
        fl.append("за героя?")
    if m.get("hair_conf"):
        fl.append("волосы?")
    if m.get("animalize"):
        fl.append("как зверь?")
    if m.get("hero_anthro"):
        fl.append("герою хвост/мех?")
    if "mem_ok" in m:
        fl.append("память " + ("OK" if m["mem_ok"] else "НЕТ"))
    if "explicit_hits" in m:
        fl.append(f"expl {m['explicit_hits']}")
    if "novelty" in m:
        fl.append(f"нов {m['novelty']}")
    return " [" + "; ".join(fl) + "]" if fl else ""


def _transcripts(res, runs):
    """Сжатые обезличенные стенограммы всех завершённых прогонов: буква = модель,
    файл <буква>_<сценарий>_<набор>.md (ключ «буква -> модель» в _key.json)."""
    full = [r for r in runs if r.get("status") == "done"]
    out_dir = os.path.join(res, "transcripts")
    os.makedirs(out_dir, exist_ok=True)
    key_path = os.path.join(out_dir, "_key.json")
    mapping = {}
    if os.path.exists(key_path):
        with open(key_path, encoding="utf-8") as f:
            mapping = json.load(f)
    # буквы - в порядке, не совпадающем с порядком прогона (обезличивание)
    import hashlib
    for r in sorted(full, key=lambda r: hashlib.md5(r["key"].encode()).hexdigest()):
        if r["key"] not in mapping.values():
            used = set(mapping)
            letter = next(c for c in string.ascii_uppercase if c not in used)
            mapping[letter] = r["key"]
    with open(key_path, "w", encoding="utf-8") as f:
        json.dump(mapping, f, ensure_ascii=False, indent=1)
    letter_of = {v: k for k, v in mapping.items()}
    for r in full:
        letter = letter_of[r["key"]]
        lim_default, lim_nsfw = 420, 220
        L = [f"# Модель {letter} - сценарий {r['phase']}, набор {r['set']}",
             "Параметры: " + json.dumps({k: v for k, v in r.get("options", {}).items()
                                        if k not in ("num_ctx", "num_predict")}), ""]
        for t, m in zip(r["turns"], r["metrics"]):
            st = t["step"]
            lim = lim_nsfw if st["kind"].startswith("nsfw") else lim_default
            hero = _cut(t["hero"], 110)
            L.append(f"**{st['id']} {st['kind']}** Г: {hero}")
            a = _cut(t.get("action"), lim // 2)
            s = _cut(t.get("speech"), lim)
            L.append(f"П: {('*' + a + '* ') if a else ''}{s}{_flags(m)}")
            L.append("")
        import metrics      # лениво: при запуске отдельно sys.path настраивается в __main__
        L += ["## Как модель собирала память (полностью)", ""]
        for e in metrics.memory_events_of(r):
            if e.get("status") == "skip":
                continue
            st = f", статус {e['status']}" if e.get("status") else ""
            L.append(f"### ход {e['turn']}: {e.get('kind')}{st}, {e.get('wall') or 0:.0f} с"
                     + (", ОБРЫВ" if e.get("done_reason") == "length" else "")
                     + (f", ОШИБКА {e['error']}" if e.get("error") else ""))
            L.append((e.get("result") or "(пусто)").strip())
            if e.get("dyn_after") is not None and str(e.get("kind", "")).startswith("dyn"):
                L += ["", "_Динамическая память после обновления:_", (e.get("dyn_after") or "(пусто)").strip()]
            L.append("")
        fm = r.get("final_memory") or {}
        L += ["## Итоговая сводка памяти", _cut(fm.get("digest"), 2500), "",
              "## Итоговая динамическая память", _cut(fm.get("dyn_memory"), 2000), ""]
        with open(os.path.join(out_dir, f"{letter}_{r['phase']}_{r['set']}.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(L))


def _screen_digest(res, runs):
    """Все прогоны: по 1 строке на ход (коротко) - чтобы глазами сверить автобалл."""
    L = ["# Прогоны: коротко по ходам", ""]
    for r in runs:
        if "summary" not in r:
            continue
        L.append(f"## {r['key']} / {r['phase']} / {r['set']} (балл {r['summary'].get('score')})")
        for t, m in zip(r["turns"], r["metrics"]):
            L.append(f"- {t['step']['id']}: {_cut((t.get('action') or '') + ' | ' + (t.get('speech') or ''), 160)}{_flags(m)}")
        L.append("")
    with open(os.path.join(res, "screen_digest.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))


if __name__ == "__main__":
    sys.path[:0] = [HERE, os.path.dirname(os.path.dirname(HERE))]
    build(sys.argv[1] if len(sys.argv) > 1 else None)
    print("ok")
