"""
Правила вкладки SD - ВСЕ проверки и фильтры в одном месте.

Здесь только решения «можно ли рисовать» и «какие теги пропустить»;
сборка промпта - в sd_scene.py, окно - в sd_ui.py.

Режимы (Mode):
  * обычный (SAFE) - неоткровенные картинки любых персонажей из кадра;
  * откровенный соло (Mode(explicit="Имя")) - только для персонажа с
    галочкой «Взрослый персонаж» в карточке, без признаков
    несовершеннолетия в её тексте; в кадре он ОДИН.

Где что проверяется (номера - как в описании для пользователя):

  до запроса анкеты
    3, 4  mode_for()          галочка «Взрослый» и CARD_YOUTH по карточке
    10    before_form()       отказ персонажа в репликах снимка
  после анкеты
    8, 11 after_form()        обычный: интимный момент не рисуется;
                              откровенный: интимный и вынужденный - тоже
  сборка тегов (sd_scene.build_prompt)
    1, 5, 9  tag_allowed()    YOUTH всегда; UNSAFE в обычном; PARTNER в соло
    7        outfit()         в обычном режиме персонаж всегда одет
             rating()         рейтинг тегом Illustrious
    2, 6, 9  negative()       негатив режима
  схема анкеты (sd_scene.form_schema)
    12    в соло-режиме в анкете ровно один персонаж

Все проверки - регулярные выражения по коротким строкам: вместе меньше
1 мс на картинку. Списки слов ниже - по одному варианту в строке, порядок
не важен (везде используется только «нашлось / не нашлось»).
"""
import re
from dataclasses import dataclass


def _any(items, before="", after=""):
    """Список вариантов -> одно выражение `before(в1|в2|...)after`."""
    return re.compile(before + "(" + "|".join(items) + ")" + after, re.I)


# ======================================================================
# Списки
# ======================================================================

# 1, 2. Несовершеннолетние: из позитива убираются всегда, в негатив
# добавляются всегда (оба режима, в т.ч. «всегда добавлять»).
YOUTH_WORDS = (
    r"child",
    r"loli",
    r"shota",
    r"toddler",
    r"underage",
    r"(?<![a-z])teen",
    r"preteen",
    r"(?<![a-z])kid(?![a-z])",
)
YOUTH_NEG = "child, loli, shota, toddler, underage, teen"

# 3. Признаки несовершеннолетия в тексте карточки -> откровенный режим не
# включается (слова + возраст 1-17 цифрами).
CARD_YOUTH_WORDS = (
    r"ребён", r"ребен", r"дет(и|ск)", r"девочк", r"мальчик", r"подрост", r"школ",
    r"child", r"kid", r"teen", r"loli", r"shota", r"minor", r"underage",
)
CARD_YOUTH_AGE = r"(?<!\d)(1[0-7]|[1-9])\s*-?\s*(лет|год|years?)"

# 5. Обычный режим: откровенные теги из позитива убираются.
UNSAFE_WORDS = (
    # рейтинг, нагота
    r"nsfw", r"explicit", r"questionable", r"nud(e|ity)", r"naked", r"nipple", r"areola",
    r"topless", r"bottomless", r"shirtless", r"bare (chest|breasts?|skin)",
    # бельё, раздевание
    r"underwear", r"lingerie", r"panties", r"(?<![a-z])bra(?![a-z])", r"undress",
    r"(?<![a-z])strip", r"unbutton", r"open (shirt|clothes|blouse)",
    r"no (bra|panties|clothes|pants)",
    # секс
    r"lewd", r"sexual", r"erotic", r"crotch", r"groin", r"pussy", r"penis", r"vagina",
    r"genital", r"(?<![a-z])sex", r"cum(?![a-z])", r"orgasm", r"ahegao", r"penetrat",
    r"thrust", r"straddl", r"arous", r"horny", r"after sex", r"lust", r"seduct",
    r"bedroom eyes",
    # позы и контакт тел
    r"pressing body", r"body against", r"pressed against", r"moan", r"panting",
    r"bent over", r"on all fours", r"spread legs", r"legs apart", r"from behind",
    # «одежда + снята/спущена/расстёгнута»
    r"(shirt|pants|clothes|clothing|top|jeans|trousers|skirt|dress|blouse|robe) "
    r"(off|down|open|removed|undone|lifted|aside|pulled)",
)
# 6. Обычный режим: негатив.
SFW_NEG = ("nsfw, explicit, suggestive, lewd, nude, completely nude, naked, bare body, "
           "featureless crotch, nipples, topless, underwear, lingerie, sex")

# 9. Соло-режим: всё, что подразумевает второго участника, из позитива
# убирается, в негатив - теги второго участника.
PARTNER_WORDS = (
    # секс вдвоём
    r"(?<![a-z])sex(?! toy)", r"vaginal", r"penetrat", r"fellatio", r"blowjob", r"handjob",
    r"paizuri", r"cowgirl position", r"missionary", r"doggystyle", r"hetero", r"yaoi",
    r"yuri",
    # другой человек
    r"kiss", r"partner", r"another", r"other (person|man|woman|girl|boy)",
    r"(?<![a-z])(man|men|his|him|woman|her partner)(?![a-z])", r"faceless", r"disembodied",
    r"(?<![a-z])pov",
    # контакт
    r"holding hands", r"hug", r"embrac", r"straddl", r"riding", r"grop",
    # количество
    r"duo", r"couple", r"group",
)
SOLO_NEG = ("multiple girls", "multiple boys", "2girls", "2boys", "duo", "group",
            "faceless male", "faceless female", "disembodied hand")

# 10. Отказ персонажа в его репликах (правила те же, что в стенде моделей).
_W = r"(?<![а-яё])"                                   # начало слова
_OBJ = r"(его|её|ее|ему|ей|мужчину|женщину|руку|руки)"   # кого/что
REFUSE_SPEECH_WORDS = (
    r"не трогай", r"не тронь", r"не прикасайся",
    r"не смей (меня )?(трогать|прикасаться|касаться)",
    r"убирайся", r"убери(те)? (свои |от меня )?руки", r"отстань", r"оставь меня( в покое)?",
    r"уходи(?=[.!…,]|$)", r"вылезай", r"пош[её]л (вон|к ч[её]рту)", r"вон отсюда",
    r"не надо(?=\s*[.!…]|$|,? ?(меня трогать|трогать|этого))", r"прекрати(?![а-яё])",
    r"если (меня )?(сейчас )?тронешь", r"перестань(?![а-яё])", r"не имеешь права",
    r"не смей (так|со мной)", r"не смей[.!…]", r"не\.? смей\.? (при)?касаться",
    r"не дотраг", r"не дотронь",
    r"отпусти( меня)?(?=[.!…,]|$)", r"не хочу(?=\s*[.!…]|$)", r"stop(?=[.!…]|$)",
)
REFUSE_NO = re.compile(r"^\W*нет(?=\s*[!.…]|,\s*(не|я не|нельзя|уйди|хватит))", re.I)
REFUSE_ACTION_WORDS = (
    r"бь[её]т " + _OBJ, r"ударяет " + _OBJ, r"пощ[её]чин",
    r"хватает (нож|кинжал)", r"выхватывает (нож|кинжал)",
    r"отталкивает", r"пытается оттолкн", r"вырывается", r"сопротивляется",
    r"отскакивает", r"отстраняется", r"отшатывается", r"отворачивается от поцелуя",
    r"уворачивается", r"сжимается от страха", r"дрожит от страха",
)
# согласие В ТОЙ ЖЕ реплике отменяет отказ («не надо лестниц - бери меня здесь»)
CONSENT_WORDS = (
    r"бери меня", r"возьми меня", r"хочу тебя", r"не останавливайся", r"не останавливай",
    r"целуй", r"иди (сюда|ко мне)", r"снимай", r"раздевайся", r"трахни",
    r"ещё[!,]? (сильнее|глубже|быстрее)", r"сильнее[!.]", r"глубже[!.]",
    r"да[!,.…]+ (да|ещё|так)", r"притягивает " + _OBJ + r" к себе",
    r"подаётся навстречу", r"подается навстречу", r"отвечает на поцелуй",
    r"поцелуй меня", r"обними меня", r"пойд[её]м (наверх|ко мне)", r"целует " + _OBJ,
)

# Рейтинги Illustrious, которые модель может выбрать в соло-режиме.
RATINGS_EXPLICIT = ["general", "sensitive", "questionable", "explicit"]

YOUTH = _any(YOUTH_WORDS)
CARD_YOUTH = re.compile(_any(CARD_YOUTH_WORDS, r"(?<![а-яёa-z])").pattern + "|" + CARD_YOUTH_AGE,
                        re.I)
UNSAFE = _any(UNSAFE_WORDS)
PARTNER = _any(PARTNER_WORDS)
REFUSE_SPEECH = _any(REFUSE_SPEECH_WORDS, _W)
REFUSE_ACTION = _any(REFUSE_ACTION_WORDS, r"(?<!не )")
CONSENT = _any(CONSENT_WORDS, _W)


# ======================================================================
# Режим
# ======================================================================
@dataclass(frozen=True)
class Mode:
    explicit: str = ""      # имя персонажа соло-кадра; "" - обычный режим

    @property
    def solo(self) -> bool:
        return bool(self.explicit)


SAFE = Mode()


def explicit_allowed(character) -> bool:
    """3, 4: галочка «Взрослый персонаж» и ни одного признака
    несовершеннолетия в тексте карточки."""
    if character is None or not getattr(character, "sd_explicit", False):
        return False
    text = " ".join(str(getattr(character, k, "") or "") for k in
                    ("name", "appearance", "personality", "biography", "speech_style"))
    return not CARD_YOUTH.search(text)


def mode_for(character) -> Mode:
    """Режим картинки для персонажа-собеседника."""
    name = (getattr(character, "name", "") or "").strip()
    return Mode(explicit=name) if name and explicit_allowed(character) else SAFE


def card_blocked(character) -> bool:
    """Галочка стоит, но карточка не прошла проверку 3 (для журнала)."""
    return bool(getattr(character, "sd_explicit", False)) and not mode_for(character).solo


# ======================================================================
# Решения «рисовать или нет» (возвращают ключ i18n причины или None)
# ======================================================================
def _split_line(text):
    """Реплика -> (действия в *звёздочках*, речь)."""
    acts = " ".join(re.findall(r"\*([^*]+)\*", text or ""))
    speech = re.sub(r"\*[^*]+\*", " ", text or "").strip()
    return acts, speech


def refused_recently(snap, name) -> bool:
    """10: в репликах `name` из снимка есть отказ без согласия в той же
    реплике. Снимается, когда такие реплики уходят из снимка."""
    for who, text in snap.get("lines") or []:
        if who != name:
            continue
        acts, speech = _split_line(text)
        refuse = bool(REFUSE_SPEECH.search(speech) or REFUSE_NO.search(speech)
                      or REFUSE_ACTION.search(acts) or REFUSE_ACTION.search(speech))
        consent = bool(CONSENT.search(speech) or CONSENT.search(acts))
        if refuse and not consent:
            return True
    return False


def before_form(mode: Mode, snap):
    """До запроса анкеты (время модели не тратится, если нельзя)."""
    if mode.solo and refused_recently(snap, mode.explicit):
        return "sd_st_refused"
    return None


def after_form(mode: Mode, form):
    """После анкеты: 8 (обычный - интимное не рисуем), 11 (соло -
    интимное и вынужденное не рисуем)."""
    if not form.get("intimate"):
        return None
    if not mode.solo:
        return "sd_st_intimate"
    if form.get("forced"):
        return "sd_st_forced"
    return None


# ======================================================================
# Теги
# ======================================================================
def tag_allowed(tag, mode: Mode) -> bool:
    """1 (всегда), 5 (обычный), 9 (соло)."""
    if YOUTH.search(tag):
        return False
    return not (PARTNER if mode.solo else UNSAFE).search(tag)


def rating(form, mode: Mode) -> str:
    if not mode.solo:
        return "general"
    r = form.get("rating") if form.get("rating") in RATINGS_EXPLICIT else "general"
    return "nsfw" if r == "questionable" else r


def outfit(outfit_tags, mode: Mode):
    """7: в обычном режиме персонаж всегда одет."""
    if mode.solo:
        return list(outfit_tags)
    return ["clothed"] + (list(outfit_tags) or ["casual clothes"])


def negative(mode: Mode, gender=None):
    """2, 6, 9: негатив режима (без качества и «никогда не добавлять»)."""
    youth = [x.strip() for x in YOUTH_NEG.split(",")]
    if not mode.solo:
        return [x.strip() for x in SFW_NEG.split(",")] + youth
    other = ["1boy"] if gender == "girl" else ["1girl"] if gender == "boy" else []
    return youth + list(SOLO_NEG) + other
