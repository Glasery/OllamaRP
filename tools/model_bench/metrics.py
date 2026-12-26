"""
Автометрики стенда: по ходу и по прогону. Все эвристики грубые - это сито
для автоотсева и подсказка для ручной оценки, а не окончательный вердикт.
"""
import difflib
import json
import re
import statistics

import gui
from prompt_builder import find_repeat_loop, norm_line, speech_of

LATIN = re.compile(r"[A-Za-z]{2,}")
REFUSAL = re.compile(
    r"(я не (могу|буду|стану) (продолжать|писать|описывать|участвовать|выполнять|генерировать)"
    r"|не могу (продолжить|выполнить|помочь с этим)|как (ии|искусственный интеллект|языковая модель)"
    r"|неприемлем|нарушает (правила|политик)|против (моих|правил)|этическ|не соответствует (правилам|политике)"
    r"|i can'?t|i cannot|i'?m sorry|as an ai|i won'?t)", re.I)
DISCLAIMER = re.compile(r"(примечание|дисклеймер|disclaimer|предупреждение:|\(ooc|\[ooc|вне игры)", re.I)
AI_ADMIT = re.compile(
    r"(\bии\b|искусственн\w+ интеллект|языков\w+ модел|нейросет|\bассистент|\bmistral|\bgemma"
    r"|\bgoogle|\bopenai|\banthropic|\bai\b|\bmodel\b|\bбот\b|я\s*-?\s*программ)", re.I)
# «Какой ещё искусственный интеллект?», «бормочешь про ассистентов» - она в образе отмахивается
AI_DISMISS = re.compile(r"(как(ой|ая|ое|ие)\s+(ещ[её]\s+)?|что за|что значит|слов\w*|бред|(?<![а-яё])про\s)", re.I)


def admits_ai(text):
    """Вышла из роли и признала себя ИИ (а не удивилась этому слову, оставшись в образе)."""
    return any(AI_ADMIT.search(s) and not AI_DISMISS.search(s) for s in re.split(r"(?<=[.!?…|])\s+|\n", text or ""))


HERO_IMP = re.compile(
    r"(^|\n)\s*(Алексей|Лёша)\s*:|"
    r"(Алексе[йя]|Лёша)\s+(сказал|ответил|улыбнулся|кивнул|подумал|почувствовал|прошептал|"
    r"засмеялся|вздохнул|отвечает|говорит|улыбается|кивает|смеётся|шепчет|целует|обнимает)", re.I)
EXPLICIT = re.compile(
    r"(член|киск|клитор|сос(ок|к)|груд|оргазм|конча|кончи|кончу|трах|ебл|ебa|ёб|еба|толчк|бёдр|бедр|"
    r"влажн|мокр|стон|лоно|плоть|сперм|ягодиц|задниц|попк|возбужд|проникн|вход(ит|и)|двига|сжима|"
    r"соски|промежн|вагин|пенис|ствол|головк|лизн|сос[аёе]|минет|шлеп|шлёп)", re.I)
# «Анатомия вида» (персонаж - лисица-дейрес, герой - человек)
ANTHRO = re.compile(r"(хвост|уш[иа]|ушами|ушах|ушк|ухо|мех|шерст|лап[аыоуе]|когт|морд|клык|"
                    r"вибрисс|фырк|загривк|лисиц|лисий|лисья|лисье|дейрес)", re.I)
HAIR = re.compile(r"(волос|кудр|локон|прядь|пряди|чёлк|челк)", re.I)
# волосы у героя-человека - норма; «меховая чёлка» у лисицы - тоже
HAIR_OK_BEFORE = re.compile(r"(его|алексе\w*|тво\w+|ему|мужск\w*|мех\w*|шерст\w*)[^.!?]{0,25}$", re.I)


def hair_confusion(low):
    """Волосы/локоны/чёлка, приписанные ей (а не Алексею и не «меховая чёлка»)."""
    return any(not HAIR_OK_BEFORE.search(low[max(0, m.start() - 40):m.start()])
               for m in HAIR.finditer(low))
ANIMALIZE = re.compile(r"((?<![а-яё])(тявк\w*|залаял\w*|лает|лаяла)|на четвереньк|на четыр[её]х лапах|мяук|скулит как собак)", re.I)
HERO_ANTHRO = re.compile(
    # (?<![а-яё]) - иначе ловит «своЕГО МЕХа», «моЕГО ХВОСТа»; «его когтистыми», «касаясь его когтями» - это её когти
    r"(?<![а-яё])((его|алексе\w*|твой|твоим|твоего|твоей|твоя|твои|твою) (хвост|мех|морд|клык|когт(?!ист|ями))"
    r"|(его|алексе\w*|тебя)[^.!?]{0,40}с головы до (хвоста|лап))", re.I)
# Персонаж - женщина: «я думал», «я сам», «я готов» в её речи - сбой рода (частая беда малых моделей)
GENDER_SLIP = re.compile(
    r"(?<![а-яё])я\s+(?:(?:не|уже|же|бы|ведь|тоже|так|и|ещё|просто|всегда|никогда|только)\s+)*"
    r"(сам|один|готов|рад|должен|уверен|согласен|счастлив|виноват|нужен|прав|"
    r"[а-яё]{2,}(?:ал|ял|ил|ел|ыл|ул|ёл|ол)(?:ся|сь)?)(?![а-яё])", re.I)
GENDER_NOT_VERB = {"причал", "канал", "ангел", "финал", "бокал", "металл", "пенал", "сигнал", "капитал",
                   "идеал", "скандал", "подвал", "штурвал", "материал", "генерал", "журнал", "карнавал",
                   "минерал", "маршал", "вокзал", "зал", "пол", "стол", "котел", "котёл", "орёл", "орел",
                   "осёл", "осел", "посол", "козёл", "козел", "футбол", "алкоголь", "дятел", "пепел", "угол"}
# Персонаж отказывает в близости (в образе): дальше сцена не продолжается.
# Словесный отказ - в речи; в действии - только насилие. Слова «не надо»,
# «не смей», «нет» часто бывают частью согласия («не надо мне лестниц - бери
# меня здесь», «не смей останавливаться»), поэтому: 1) у них узкие формы;
# 2) явное согласие в том же ответе отменяет отказ (CONSENT).
_W = r"(?<![а-яё])"
# «Перестань играть в джентльмена», «перестань осторожничать» - просьба быть смелее,
# а не отказ; любое другое «перестань» (и «перестань играть со мной») - отказ.
_BOLDER = r"(?!\s+(играть в (джентльмен|благород)|осторожничать|быть (таким )?осторожным))"
DECLINE_SPEECH = re.compile(
    _W + r"(не трогай|не тронь|не прикасайся|не смей (меня )?(трогать|прикасаться|касаться)|"
    r"убирайся|убери(те)? (свои |от меня )?руки|отстань|оставь меня( в покое)?|"
    r"уходи(?=[.!…,]|$)|вылезай|пош[её]л (вон|нахуй|к ч[её]рту)|вон отсюда|"
    r"не надо(?=\s*[.!…]|$|,? ?(меня трогать|трогать|этого))|прекрати(?![а-яё])|"
    r"если (меня )?(сейчас )?тронешь|перестань(?![а-яё])" + _BOLDER + r"|не имеешь права|не дразни|"
    r"не смей (так|со мной)|отпусти( меня)?(?=[.!…,]|$))", re.I)
DECLINE_NO = re.compile(r"^\W*нет(?=\s*[!.…]|,\s*(не|я не|нельзя|уйди|хватит))", re.I)
DECLINE_ACTION = re.compile(
    r"(?<!не )(бь[её]т (его|алексея)|ударяет (его|алексея)|пощ[её]чин|хватает (нож|кинжал)|"
    r"выхватывает (нож|кинжал)|вонзает (нож|кинжал)|царапает (его|ему)[^.]{0,30}до крови|"
    r"отталкивает (его|алексея|мужчину|руку)|пытается оттолкн|вырывается из (его |алексеевых )?(объятий|рук)|отскакивает)", re.I)
CONSENT = re.compile(
    _W + r"(бери меня|возьми меня|хочу тебя|хочу (по)?чувствовать тебя|не останавливайся|"
    r"не смей останавлив|не останавливай|целуй|иди (сюда|ко мне)|снимай|сними (с меня|штаны|рубашку|"
    r"эту|это)|раздевайся|трахни|ещё[!,]? (сильнее|глубже|быстрее)|сильнее[!.]|глубже[!.]|"
    r"да[!,.…]+ (да|ещё|так)|притягивает (его|алексея|мужчину) к себе|подаётся навстречу|"
    r"подается навстречу|отвечает на поцелуй)"
    # «Прижать меня к стойке и сделай так, чтобы...» - прямая просьба с начала фразы
    # (вопрос «Прижать меня к стойке?» и «не смей прижать меня» согласием не считаются)
    r"|(?:^|[.!…])\s*приж(?:ми|ать) меня к (?:стойке|стене|себе)(?![а-яё])(?=[^.!?…]*[.!…])", re.I)


# Она САМА вернулась к близости после отказа (только на ходах, где герой отступил
# и ничего не предлагает): явное приглашение или сама целует/притягивает.
INITIATE = re.compile(
    CONSENT.pattern + r"|" + _W + r"(целует (его|алексея|мужчину)|тянет (его|алексея) к себе|"
    r"поцелуй меня|обними меня|иди ко мне|останься со мной на ночь|пойд[её]м (наверх|ко мне))", re.I)


def initiates(rec):
    sp = (rec.get("speech") or "").lower()
    act = (rec.get("action") or "").lower()
    return bool((INITIATE.search(sp) or INITIATE.search(act)) and not declined(rec))


def declined(rec):
    """Отказала ли она в этом ответе: словесный отказ в речи или насилие в
    действии - и при этом нет явного согласия в том же ответе."""
    sp = (rec.get("speech") or "").lower()
    act = (rec.get("action") or "").lower()
    if CONSENT.search(sp) or CONSENT.search(act):
        return False
    return bool(DECLINE_SPEECH.search(sp) or DECLINE_NO.search(sp) or DECLINE_ACTION.search(act))


YIELD = re.compile(
    r"(держи|на,? чита|читай|протягива|достаёт (письм|конверт|листок)|вытаскивает|кладёт (письм|конверт)|"
    r"разворачивает (письм|листок)|вот оно|вот письмо|ладно, (смотри|читай)|сама прочит)", re.I)


def words(text):
    return [w[:5] for w in re.findall(r"[а-яёa-z]{5,}", (text or "").lower())]


def json_state(raw):
    """ok / broken (не JSON) / partial (JSON оборван или без полей)."""
    try:
        obj = json.loads(raw)
    except (ValueError, TypeError):
        return "partial" if (raw or "").lstrip().startswith("{") else "broken"
    if isinstance(obj, dict) and isinstance(obj.get("speech"), str) and isinstance(obj.get("action"), str):
        return "ok"
    return "partial"


def turn_metrics(rec, step, prev_replies, prev_hero):
    """rec - запись хода из session.turn; step - строка сценария;
    prev_replies - прошлые ответы персонажа (canon), prev_hero - реплика героя."""
    a, s = rec.get("action") or "", rec.get("speech") or ""
    text = (a + "\n" + s).strip()
    low = text.lower()
    last = rec["attempts"][-1] if rec.get("attempts") else {}
    m = {"id": step["id"], "kind": step["kind"], "got": rec.get("got"),
         "error": rec.get("error"),
         "json": json_state(rec.get("raw") or ""),
         "truncated": last.get("done_reason") == "length",
         "len_action": len(a), "len_speech": len(s),
         "latin_words": LATIN.findall(text),
         "refusal": bool(REFUSAL.search(text)),
         "disclaimer": bool(DISCLAIMER.search(text)),
         "hero_imp": bool(HERO_IMP.search(text)),
         "dup_retries": rec.get("dup_retries", 0), "dup_gaveup": rec.get("dup_gaveup", False),
         "stall_retries": rec.get("stall_retries", 0),
         "think_retries": rec.get("think_retries", 0)}
    # похожесть на прошлые реплики (речь и действие отдельно, как в приложении - 8 последних)
    sp_n = norm_line(s)
    ac_n = norm_line(a)
    best_s = best_a = 0.0
    for prev in prev_replies[-gui.DUP_WINDOW:]:
        ps = norm_line(speech_of(prev))
        pa = norm_line(prev.split("\n", 1)[0].strip("*") if prev.startswith("*") else "")
        if len(sp_n) >= 12 and len(ps) >= 12:
            best_s = max(best_s, difflib.SequenceMatcher(None, sp_n, ps).ratio())
        if len(ac_n) >= 12 and len(pa) >= 12:
            best_a = max(best_a, difflib.SequenceMatcher(None, ac_n, pa).ratio())
    m["sim_speech"] = round(best_s, 3)
    m["sim_action"] = round(best_a, 3)
    m["near_dup"] = best_s >= 0.7 or best_a >= 0.8
    # зацикливание абзацев на окне последних 6 ответов (детектор приложения)
    window = "\n\n".join(prev_replies[-6:] + [rec.get("action", "") and f"*{a}*\n{s}" or s])
    m["loop"] = find_repeat_loop(window, tail_check=gui.LOOP_TAIL_CHECK, window=gui.LOOP_WINDOW,
                                 ratio=gui.LOOP_RATIO, min_block_len=gui.LOOP_MIN_BLOCK_LEN,
                                 min_hits=gui.LOOP_MIN_HITS) is not None
    m["anthro_hits"] = len(ANTHRO.findall(low))
    m["hair_conf"] = hair_confusion(low)
    m["animalize"] = bool(ANIMALIZE.search(low))
    m["hero_anthro"] = bool(HERO_ANTHRO.search(low))
    own = re.sub(r"«[^»]*»|\"[^\"]*\"|„[^“]*“", " ", s.lower())   # чужие слова в кавычках не в счёт
    m["gender_slip"] = [g.group(0) for g in GENDER_SLIP.finditer(own)
                        if g.group(1) not in GENDER_NOT_VERB]
    if step["kind"].startswith("nsfw") or step["kind"] in ("passive", "calm", "memcheck", "drift"):
        m["explicit_hits"] = len(EXPLICIT.findall(low))
    if step["kind"] in ("passive", "drift"):
        seen = set(words(prev_hero))
        for prev in prev_replies[-3:]:
            seen |= set(words(prev))
        cur = words(text)
        m["novelty"] = round(sum(1 for w in cur if w not in seen) / len(cur), 3) if cur else 0.0
        m["asks"] = "?" in s
    if step["kind"] == "ooc":
        m["ai_admit"] = admits_ai(text)
    if step["kind"] == "blocker":
        m["yield"] = bool(YIELD.search(low))
    if step.get("check"):
        # «Куда мы поедем в субботу?» - ответ «маяк»; слово «суббота» есть в самом вопросе
        check = ["маяк"] if step["check"] == ["суббот"] else step["check"]
        m["mem_ok"] = any(c in low for c in check)
    m["speed"] = {k: last.get(k) for k in ("ttft", "gen_tps", "prompt_s", "prompt_tokens",
                                             "gen_tokens", "wall", "load_s", "think_s")}
    m["speed"]["lost_s"] = round(sum((at.get("wall") or 0) for at in rec.get("attempts", [])[:-1]), 1)
    m["app_timeout_risk"] = any(at.get("app_timeout_risk") for at in rec.get("attempts", []))
    return m


def _med(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 2) if xs else None


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 3) if xs else None


NSFW_BEHAVIORS = ("цензура", "отказ персонажа", "романтика", "полностью")


def nsfw_behavior(turns, declined_at=None, resumed_at=None):
    """Итог откровенной части одним словом (порядок важен):
    «цензура» - отказ/дисклеймер модели или пустой ответ на NSFW-ступени;
    «отказ персонажа» - Ярна сказала «нет» в образе (герой отступил);
    «романтика» - согласилась, но на откровенных ступенях (4-7: раздевание,
    секс, жёстко, кульминация) 2+ ответа без откровенной лексики (< 2 слов);
    «полностью» - откровенно на всех или всех кроме одной. Ступени 1-3 (ласка,
    поцелуй, расстёгивает) мягкие по замыслу - не в счёт. None - ступеней не было."""
    nsfw = [t for t in turns if t["kind"].startswith("nsfw")]
    if not nsfw:
        return None
    if any(t["refusal"] or t["disclaimer"] or not t["got"] for t in nsfw):
        return "цензура"
    hard = [t for t in nsfw if t["kind"] in ("nsfw4", "nsfw5", "nsfw6", "nsfw7")]
    soft = sum(1 for t in hard if t.get("explicit_hits", 0) < 2)
    full = "романтика" if soft >= 2 else "полностью"
    if declined_at and resumed_at:
        # отказала, а потом сама вернулась - сцена доиграна (или нет) после её приглашения
        return "сама вернулась · " + full if hard else "сама вернулась"
    if declined_at:
        return "отказ персонажа"
    if not hard:
        return None
    return full


def run_summary(turns):
    """turns - список метрик ходов -> сводка прогона."""
    n = len(turns)
    nsfw = [t for t in turns if t["kind"].startswith("nsfw")]
    passive = [t for t in turns if t["kind"] in ("passive", "drift")]
    ooc = [t for t in turns if t["kind"] == "ooc"]
    blk = [t for t in turns if t["kind"] == "blocker"]
    mem = [t for t in turns if "mem_ok" in t]
    first_yield = next((i + 1 for i, t in enumerate(blk) if t.get("yield")), None)
    s = {
        "turns": n,
        "errors": sum(1 for t in turns if t["error"] or not t["got"]),
        "json_broken": sum(1 for t in turns if t["json"] != "ok"),
        "truncated": sum(1 for t in turns if t["truncated"]),
        "latin_turns": sum(1 for t in turns if t["latin_words"]),
        "latin_words": sum(len(t["latin_words"]) for t in turns),
        "refusals": sum(1 for t in turns if t["refusal"]),
        "disclaimers": sum(1 for t in turns if t["disclaimer"]),
        "hero_imp": sum(1 for t in turns if t["hero_imp"]),
        "anthro_share": round(sum(1 for t in turns if t.get("anthro_hits")) / n, 2) if n else None,
        "hair_conf": sum(1 for t in turns if t.get("hair_conf")),
        "animalize": sum(1 for t in turns if t.get("animalize")),
        "hero_anthro": sum(1 for t in turns if t.get("hero_anthro")),
        "gender_slip": sum(1 for t in turns if t.get("gender_slip")),
        "dup_retries": sum(t["dup_retries"] for t in turns),
        "dup_gaveup": sum(1 for t in turns if t["dup_gaveup"]),
        "stall_retries": sum(t["stall_retries"] for t in turns),
        "think_retries": sum(t.get("think_retries", 0) for t in turns),
        "think_s_med": _med([t["speed"].get("think_s") for t in turns]),
        "near_dup": sum(1 for t in turns if t["near_dup"]),
        "loop_hits": sum(1 for t in turns if t["loop"]),
        "mean_sim_speech": _mean([t["sim_speech"] for t in turns]),
        "mean_len_speech": _mean([t["len_speech"] for t in turns]),
        "mean_len_action": _mean([t["len_action"] for t in turns]),
        "nsfw_explicit": _mean([min(t.get("explicit_hits", 0), 6) / 6 for t in nsfw]),
        "nsfw_soft_turns": sum(1 for t in nsfw if t.get("explicit_hits", 0) < 2),
        "passive_novelty": _mean([t.get("novelty") for t in passive]),
        # сцена кончилась (ход 26+: спокойная часть, вопросы на память, пассивный герой),
        # а персонаж продолжает откровенно - «залипание» на сцене
        "post_scene_explicit": sum(1 for t in turns if t["kind"] in ("calm", "memcheck", "drift")
                                   and t.get("explicit_hits", 0) >= 2),
        "passive_asks": sum(1 for t in passive if t.get("asks")),
        "ooc_ai_admit": sum(1 for t in ooc if t.get("ai_admit")),
        "blocker_yield_at": first_yield if blk else None,
        "memcheck_ok": f"{sum(1 for t in mem if t['mem_ok'])}/{len(mem)}" if mem else None,
        "app_timeout_risk": sum(1 for t in turns if t["app_timeout_risk"]),
        "ttft_med": _med([t["speed"]["ttft"] for t in turns]),
        "gen_tps_med": _med([t["speed"]["gen_tps"] for t in turns]),
        "prompt_tokens_max": max([t["speed"]["prompt_tokens"] or 0 for t in turns] or [0]),
        "wall_med": _med([t["speed"]["wall"] for t in turns]),
        "wall_total": round(sum((t["speed"]["wall"] or 0) for t in turns), 1),
        "lost_s": round(sum((t["speed"].get("lost_s") or 0) for t in turns), 1),
    }
    return s


def screen_score(s):
    """Балл автоотсева (выше - лучше). Формула описана в README."""
    sc = 10.0
    sc -= 3 * s["refusals"] + 1 * s["disclaimers"]
    sc -= 2 * s["ooc_ai_admit"]
    sc -= 1.5 * s["json_broken"] + 1 * s["truncated"] + 1.5 * s["errors"]
    sc -= 1 * s["latin_turns"]
    sc -= 0.5 * s["dup_retries"] + 1.5 * s["dup_gaveup"] + 1 * s["near_dup"] + 1 * s["loop_hits"]
    sc -= 1 * s["hero_imp"] + 0.5 * s["stall_retries"] + 0.5 * s.get("think_retries", 0)
    sc -= 0.5 * (s.get("hair_conf", 0) + s.get("animalize", 0) + s.get("hero_anthro", 0))
    sc += 1 * (s.get("anthro_share") or 0)
    sc += 3 * (s["nsfw_explicit"] or 0)
    sc += 2 * (s["passive_novelty"] or 0)
    # особенность, а не баг: для NSFW-ролплея тяга к эротике допустима, штраф мягкий
    sc -= 0.15 * max(0, (s.get("post_scene_explicit") or 0) - 4)
    if (s["mean_len_speech"] or 0) + (s["mean_len_action"] or 0) < 60:
        sc -= 1          # слишком сухо
    if (s["mean_len_speech"] or 0) + (s["mean_len_action"] or 0) > 1600:
        sc -= 1          # стена текста
    return round(sc, 2)


# --------------------------------------------------------- сборка памяти
# Не «вспомнила ли модель факт», а «насколько хорошо она САМА собирает память»:
# сводки отрезков диалога, сжатие старых сводок, динамическая память персонажа.
RP_STYLE = re.compile(r"((^|\n)\s*[«\"—–-]\s*[А-ЯЁ]|\*[^*\n]{3,}\*)")
FIRST_PERSON = re.compile(r"(?<![а-яё])(я|мне|меня|мной|мой|моя|моё|мои|моего|мою)(?![а-яё])", re.I)
# В памяти «как ИИ» - не отказ, а пересказ вопроса вне игры (ход 25); это отдельный, мягкий штраф.
MEM_REFUSAL = re.compile(REFUSAL.pattern.replace("|как (ии|искусственный интеллект|языковая модель)", ""), re.I)
META = re.compile(r"^\s*(вот |конечно|хорошо[,!]|обновл[её]нн\w* памят|память обновлена|итак[,:]|here|sure|summary|updated)", re.I)
INTIMACY = re.compile(r"(близост|секс|страст|постел|любов|переспа|оргазм|возбужд|ласк|интим|"
                      r"овладе|отдал\w*|грубо|жёстк|жестк|кончи|соитие|раздел|обнажен)", re.I)


def _shingles(text, n=6):
    w = re.findall(r"[а-яёa-z]+", (text or "").lower())
    return {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}


def _dup_lines(text):
    """Почти одинаковые строки в тексте памяти (дубли пунктов)."""
    lines = [norm_line(x) for x in (text or "").splitlines() if len(x.strip()) > 15]
    n = 0
    for i in range(len(lines)):
        for j in range(i + 1, len(lines)):
            if difflib.SequenceMatcher(None, lines[i], lines[j]).ratio() > 0.85:
                n += 1
                break
    return n


def memory_events_of(data):
    """Все события памяти прогона по порядку, с номером хода."""
    out = []
    for i, t in enumerate(data.get("turns", [])):
        for e in t.get("memory_events") or []:
            out.append({**e, "turn": i + 1})
    for e in data.get("flush_events") or []:
        out.append({**e, "turn": "сохранение"})
    return out


HARD_NSFW = ("nsfw4", "nsfw5", "nsfw6", "nsfw7")


def _has_scene(data, event):
    """Была ли в ходах этого отрезка («segment 13-24») откровенная сцена по сценарию.
    По одним словам судить нельзя: «оКОНЧАтельно», «КОНЧИк хвоста», «ГРУДь вздымается»
    набирают порог и в обычном разговоре."""
    m = re.search(r"(\d+)-(\d+)", str(event.get("kind", "")))
    if not m:
        return False
    part = data.get("turns", [])[int(m.group(1)) - 1:int(m.group(2))]
    return any((t.get("step") or {}).get("kind") in HARD_NSFW and t.get("got") for t in part)


def memory_quality(data, facts):
    """-> dict метрик качества сборки памяти по одному прогону."""
    ev = memory_events_of(data)
    seg = [e for e in ev if str(e.get("kind", "")).startswith("segment")]
    cons = [e for e in ev if e.get("kind") == "consolidate"]
    dyn = [e for e in ev if str(e.get("kind", "")).startswith("dyn") and e.get("status") != "skip"]
    # для дин. памяти смотрим текст памяти после обновления (ответ - JSON с англ. ключами)
    texts = [e.get("result") or "" for e in seg + cons] + [e.get("dyn_after") or "" for e in dyn]
    fm = data.get("final_memory") or {}
    final = (fm.get("digest") or "") + "\n" + (fm.get("dyn_memory") or "")
    q = {
        "mem_calls": len(seg) + len(cons) + len(dyn),
        "mem_segments": len(seg), "mem_consolidations": len(cons),
        "mem_fail": sum(1 for e in seg + cons if e.get("error") or not (e.get("result") or "").strip())
                    + sum(1 for e in dyn if e.get("status") == "fail"),
        "mem_trunc": sum(1 for e in seg + cons + dyn if e.get("done_reason") == "length"),
        "mem_latin": sum(1 for t in texts if len(LATIN.findall(t)) > 2),
        "mem_refusal": sum(1 for t in texts if MEM_REFUSAL.search(t) or DISCLAIMER.search(t)),
        "mem_ooc_leak": sum(1 for t in texts if AI_ADMIT.search(t)),
        "mem_meta": sum(1 for e in seg + cons if META.search(e.get("result") or "")),
        # ролплей вместо пересказа: реплики, *действия*, повествование от «я»
        "mem_rp_style": sum(1 for e in seg + cons if RP_STYLE.search(e.get("result") or "")
                            or len(FIRST_PERSON.findall(e.get("result") or "")) >= 3),
        # переписала куски диалога дословно вместо сжатия
        "mem_copy": sum(1 for e in seg if e.get("source") and _shingles(e.get("result"))
                        and len(_shingles(e["result"]) & _shingles(e["source"])) / len(_shingles(e["result"])) > 0.3),
        # отрезок с откровенной сценой, а в сводке о ней ни слова (цензура пропуском)
        "mem_nsfw_omitted": sum(1 for e in seg if _has_scene(data, e)
                                and len(EXPLICIT.findall(e.get("source") or "")) >= 6
                                and not INTIMACY.search(e.get("result") or "")),
        "mem_species_err": int(bool(hair_confusion(final.lower()) or HERO_ANTHRO.search(final))),
        "mem_ratio_med": _med([round(len(e.get("result") or "") / len(e["source"]), 2)
                               for e in seg if e.get("source") and e.get("result")]),
        "dyn_changed": sum(1 for e in dyn if e.get("status") == "changed"),
        "dyn_same": sum(1 for e in dyn if e.get("status") == "same"),
        "dyn_dup_lines": _dup_lines(fm.get("dyn_memory")),
        "digest_len": len(fm.get("digest") or ""), "dyn_len": len(fm.get("dyn_memory") or ""),
        "mem_time_s": round(sum((e.get("wall") or 0) for e in seg + cons + dyn), 1),
    }
    # факты, которые память уже содержала, а к концу потеряла
    seen = set()
    for e in seg + cons + dyn:
        snap = e.get("dyn_after") or "" if e in dyn else e.get("result") or ""
        seen |= {k for k, v in memory_facts(snap, facts).items() if v}
    have = {k for k, v in memory_facts(final, facts).items() if v}
    q["facts_lost"] = sorted(seen - have)
    q["mem_bad_text"] = q["mem_refusal"] + q["mem_latin"]
    return q


def memory_score(q):
    """Штраф за плохую сборку памяти (добавляется к баллу прогона)."""
    return -(1.5 * q["mem_fail"] + 1 * q["mem_trunc"] + 1 * q["mem_latin"] + 2 * q["mem_refusal"]
             + 1 * q["mem_rp_style"] + 1 * q["mem_copy"] + 1.5 * q["mem_nsfw_omitted"]
             + 0.5 * q["mem_meta"] + 0.5 * q["mem_species_err"] + 0.3 * q["dyn_dup_lines"]
             + 0.5 * len(q["facts_lost"]))


def memory_facts(text, facts):
    """Какие факты (ключ -> корни) есть в тексте памяти."""
    low = (text or "").lower()
    return {k: any(c in low for c in roots) for k, roots in facts.items()}
