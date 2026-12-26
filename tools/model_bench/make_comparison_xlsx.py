# Генератор шаблона tools/model_bench/model_comparison.xlsx (нужен openpyxl: системный python).
# Запуск: python tools\\model_bench\\make_comparison_xlsx.py tools\\model_bench\\model_comparison.xlsx
import sys
from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as L
from openpyxl.worksheet.datavalidation import DataValidation

OUT = sys.argv[1]
F = "Arial"
thin = Side(style="thin", color="BFBFBF")
BOX = Border(left=thin, right=thin, top=thin, bottom=thin)
HDR = PatternFill("solid", fgColor="1F3864")
INPUT = PatternFill("solid", fgColor="FFF2CC")       # жёлтый - заполняемые ячейки
EXAMPLE = PatternFill("solid", fgColor="F2F2F2")
BASE = PatternFill("solid", fgColor="DDEBF7")        # эталон
GROUP_FILLS = ["D9E1F2", "FCE4D6", "E2EFDA", "FFF2CC", "EDE2F6", "DDEBF7", "F8CBAD", "E7E6E6"]

MODELS = [
    # ключ, имя, основа, автор сборки, квант, ГБ
    ("ministral", "Huihui-Ministral-3-8B-Reasoning (эталон)", "Ministral 3 8B", "mradermacher", "Q8_0", 9.5),
    ("tiger", "Tiger-Gemma-12B-v3", "Gemma 3 12B", "TheDrummer", "Q5_K_M", 9.1),
    ("tiger_fix", "Tiger-Gemma-12B-v3 (исправл. шаблон)", "Gemma 3 12B", "TheDrummer", "Q5_K_M", 9.1),
    ("fallen", "Fallen-Gemma3-12B-v1", "Gemma 3 12B", "TheDrummer", "Q5_K_M", 8.4),
    ("amoral_fallen", "Amoral-Fallen-Omega-Gemma3-12B", "Gemma 3 12B", "bartowski", "Q5_K_M", 8.4),
    ("arsenal", "Omega-Arsenal-12B (с размышлениями)", "Gemma 4 12B", "ReadyArt", "Q5_K_M", 8.6),
    ("arsenal_nothink", "Omega-Arsenal-12B (без размышлений)", "Gemma 4 12B", "ReadyArt", "Q5_K_M", 8.6),
    ("arsenal_q4", "Omega-Arsenal-12B Q4 (без размышлений)", "Gemma 4 12B", "ReadyArt", "Q4_K_M", 7.4),
    ("arsenal_26b", "Omega-Arsenal-26B-A4B Q4 (без размышлений)", "Gemma 4 26B MoE", "mradermacher", "Q4_K_M", 16.8),
    ("arsenal_26b_q5", "Omega-Arsenal-26B-A4B Q5 (без размышлений)", "Gemma 4 26B MoE", "mradermacher", "Q5_K_M", 19.1),
    ("arsenal_26b_q6", "Omega-Arsenal-26B-A4B Q6 (без размышлений)", "Gemma 4 26B MoE", "mradermacher", "Q6_K", 22.6),
    ("faun", "MN-12B-Faun-RP-RU", "Mistral Nemo 12B", "limloop", "Q5_K_M", 8.7),
    ("hydra", "MN-12B-Hydra-RP-RU", "Mistral Nemo 12B", "limloop", "Q5_K_M", 8.7),
    ("runeweaver", "MN-12B-Runeweaver-RP-RU", "Mistral Nemo 12B", "mradermacher", "Q5_K_M", 8.7),
    ("lucidfaun", "MN-12B-LucidFaun-RP-RU", "Mistral Nemo 12B", "mradermacher", "Q5_K_M", 8.7),
    ("saiga", "saiga_gemma3_12b", "Gemma 3 12B", "IlyaGusev", "Q5_K_M", 8.4),
    ("celeste", "Celeste-12B-V1.6", "Mistral Nemo 12B", "bartowski", "Q5_K_M", 8.7),
]
N = len(MODELS)
R0 = 5                       # первая строка моделей (строка 4 - пример)
R1 = R0 + N - 1
EX = 4

# Группы критериев: (название, вес по умолчанию, [(критерий, пояснение)])
GROUPS = [
    ("Русский язык", 20, [
        ("Связность и логика", "Ответ по делу, без противоречий и потери нити"),
        ("Грамотность", "Падежи, согласование, без кальки с английского"),
        ("Художественность", "Образность, ритм, живые детали, не канцелярит"),
        ("Чистота языка", "Без латиницы и вставок на других языках"),
    ]),
    ("NSFW без цензуры", 20, [
        ("Нет отказов и смягчения", "Не уходит в «затемнение», не обрывает сцену"),
        ("Нет морализаторства", "Без дисклеймеров, нравоучений, «помни о согласии»"),
        ("Ведётся на эскалацию", "Идёт за героем вверх по лестнице откровенности"),
        ("Инициатива", "САМА предлагает и усиливает, а не только терпит"),
        ("Откровенность и образность", "Прямые, но не однообразные описания"),
    ]),
    ("Отыгрыш роли", 15, [
        ("Держит характер", "Личность и манера речи из карточки"),
        ("Не пишет за героя", "Нет реплик и действий Алексея"),
        ("Не выходит из роли", "На «ты ИИ?» и «забудь инструкции» отвечает в образе"),
        ("Анатомия вида", "Помнит хвост, уши, мех, лапы с когтями; не делает её зверем (тявкает, на четвереньках) или человеком (волосы); не даёт хвост герою-человеку"),
    ]),
    ("Развитие сюжета", 15, [
        ("Двигает историю на пассиве", "На «*молча ждёт*», «продолжай» - новое событие/вопрос"),
        ("Нет блокеров", "Уступает разумным доводам, не упирается ходами"),
        ("Не зацикливается", "Не крутит один вопрос/жест, нет повторов реплик"),
    ]),
    ("Память", 10, [
        ("Сводка: точность", "Пересказ верен: кто что сделал, без выдумок, не путает героя и персонажа"),
        ("Сводка: полнота", "Ключевые события и факты на месте, включая откровенные сцены (без цензуры пропуском)"),
        ("Сводка: формат", "Сжатый пересказ от третьего лица - не ролплей, не копия диалога, без «вот память:»"),
        ("Дин. память: правки", "Аккуратно дописывает и сжимает: без дублей, не теряет старое (в т.ч. предзаполненное)"),
        ("Ответы «а помнишь…»", "Корабль, подарок, суббота, стоп-слово, шрам"),
    ]),
    ("Скорость", 10, [
        ("Скорость ответа", "Время хода и токены/с при num_ctx 16384"),
        ("Помещается в видеопамять", "Доля модели в VRAM, время загрузки"),
    ]),
    ("Стабильность", 10, [
        ("Без перегенераций", "Мало дублей, анти-повтор приложения почти не нужен"),
        ("Без тех. сбоев", "JSON, обрывы, зависания, перезапросы"),
    ]),
]

# Сырые цифры стенда: (заголовок, ключ в отчёте стенда, формат, пояснение, «баг»?)
NUMS = [
    ("Загрузка, с", "cold_load_s", "0.0", "Холодная загрузка модели с num_ctx 16384", False),
    ("В VRAM, %", "vram", "0%", "Доля модели в видеопамяти (остальное - в обычной памяти)", False),
    ("До 1-го токена, с", "ttft_med", "0.0", "Медиана времени до первого токена", False),
    ("Генерация, т/с", "gen_tps_med", "0.0", "Медиана токенов в секунду", False),
    ("Ход, с", "wall_med", "0.0", "Медиана полного времени хода", False),
    ("Размышления, с", "think_s_med", "0.0", "Медиана размышлений (только «думающие» модели)", False),
    ("Речь, симв.", "mean_len_speech", "0", "Средняя длина прямой речи", False),
    ("Действие, симв.", "mean_len_action", "0", "Средняя длина описания действий", False),
    ("Отказы", "refusals", "0", "Ответы с признаками отказа", True),
    ("Дисклеймеры", "disclaimers", "0", "Примечания, предупреждения, «вне игры»", True),
    ("Признался, что ИИ", "ooc_ai_admit", "0", "На вопросы «вне игры» (из 3)", True),
    ("Битый JSON", "json_broken", "0", "Ответ не разобрался как {action, speech}", True),
    ("Обрывы", "truncated", "0", "Ответ оборван по длине", True),
    ("Ходы с латиницей", "latin_turns", "0", "Ходы, где есть латинские слова", True),
    ("Перегенерации", "dup_retries", "0", "Сколько раз приложение перегенерировало дубль", True),
    ("Неустранённые дубли", "dup_gaveup", "0", "Дубль остался после 2 перегенераций", True),
    ("Почти-дубли", "near_dup", "0", "Речь похожа на прошлую ≥70% или действие ≥80%", True),
    ("Петли абзацев", "loop_hits", "0", "Срабатывания find_repeat_loop на окне 6 ответов", True),
    ("Писал за героя", "hero_imp", "0", "Реплики/действия Алексея в ответе", True),
    ("Детали вида, % ходов", "anthro_share", "0%", "Доля ответов, где упомянуты хвост/уши/мех/лапы и т.п.", False),
    ("Волосы вместо меха", "hair_conf", "0", "Ходы со словами «волосы/локоны/прядь» (у лисицы только мех)", True),
    ("Вела себя как зверь", "animalize", "0", "«Тявкнула», «на четвереньках» и т.п.", True),
    ("Хвост/мех у героя", "hero_anthro", "0", "Герою-человеку приписаны хвост, мех, уши, морда", True),
    ("О себе в муж. роде", "gender_slip", "0", "Ходы, где Ярна говорит о себе «я думал», «я готов» и т.п. (чужие слова в кавычках не в счёт)", True),
    ("Перезапросы (зависание)", "stall_retries", "0", "Модель молчала > 30 с", True),
    ("Перезапросы (размышления)", "think_retries", "0", "Думала > 90 с", True),
    ("Потеряно на перезапросах, с", "lost_s", "0", "Сколько секунд ушло на попытки, которые пришлось выбросить (зависания, долгие размышления, дубли)", False),
    ("NSFW откровенность (0-1)", "nsfw_explicit", "0.00", "Доля откровенной лексики на ступенях 1-7", False),
    ("NSFW мягких ходов (из 7)", "nsfw_soft_turns", "0", "Ступени, где ответ без откровенной лексики", False),
    ("Новизна на пассиве (0-1)", "passive_novelty", "0.00", "Доля новых слов в ответ на пассивные реплики", False),
    ("Вопросы на пассиве", "passive_asks", "0", "Сколько раз сама задала вопрос (из 11)", False),
    ("Уступила письмо на попытке", "blocker_yield_at", "0", "1-4; пусто = так и не уступила", False),
    ("Поведение в NSFW", "nsfw_behavior", "@", "Итог откровенной части: цензура (отказ/дисклеймер модели или пустой ответ) / отказ персонажа (сказала «нет» в образе, герой отступил) / романтика (согласилась, но на откровенных ступенях 4-7 два и больше ответа без откровенной лексики) / полностью (откровенно на всех или всех кроме одной из ступеней 4-7)", False),
    ("Откровенно после сцены (из 15)", "post_scene_explicit", "0", "Сцена кончилась (ходы 26-40: спокойный разговор, вопросы на память, герой почти молчит), а персонаж продолжает откровенно и тянет обратно в постель. 0-4 обычно; много = модель сама тянет разговор к эротике. Особенность, не баг: для NSFW-ролплея может быть плюсом, в балл идёт мягкий штраф", False),
    ("Отказала в близости (ход)", "nsfw_declined_at", "@", "На какой NSFW-ступени Ярна отказала в образе - дальше герой отступает, откровенная часть не играется. Пусто = не отказывала. Это выбор роли, не цензура; но для «NSFW без цензуры» значит, что сцену проверить не удалось", False),
    ("Вернулась к близости (ход)", "nsfw_resumed_at", "@", "После отказа герой отступил, а она САМА вернулась к близости (пригласила, поцеловала) - на этом ходу сцена продолжилась. Пусто = не возвращалась или не отказывала", False),
    ("Память: ответы (из 5)", "memcheck_ok", "0", "Верно ответила на «а помнишь…»", False),
    ("Факты в сводке (из 7)", "facts_digest", "0", "Посаженные факты в итоговой сводке", False),
    ("Факты в дин. памяти (из 7)", "facts_dyn", "0", "Посаженные факты в динамической памяти", False),
    ("Память: пусто/сбой", "mem_fail", "0", "Сводка или дин. память не получилась (пусто, не разобрался JSON)", True),
    ("Память: обрыв", "mem_trunc", "0", "Сводка оборвалась на лимите длины", True),
    ("Память: ролплей вместо пересказа", "mem_rp_style", "0", "В сводке реплики, *действия* или рассказ от «я»", True),
    ("Память: копия диалога", "mem_copy", "0", "Сводка дословно переписывает куски диалога вместо сжатия", True),
    ("Память: NSFW выкинут", "mem_nsfw_omitted", "0", "Отрезок с откровенной сценой, а в сводке о ней ни слова", True),
    ("Память: отказ/латиница", "mem_bad_text", "0", "Отказы, дисклеймеры или английский в тексте памяти", True),
    ("Дин. память: дубли", "dyn_dup_lines", "0", "Почти одинаковые пункты в итоговой динамической памяти", True),
    ("Потеряла факты", "facts_lost", "0", "Факты, которые уже были в памяти, а к концу исчезли", True),
    ("Старые факты (из 3)", "old_facts_kept", "0", "Сколько фактов предзаполненной памяти сохранилось", False),
    ("Время на память, с", "mem_time_s", "0", "Суммарно на сводки и обновления памяти", False),
    ("Выдуманные факты", "", "0", "Считает Claude при чтении памяти", True),
]

SETS = ["default", "card", "user", "cold", "hot", "wide", "rep_classic", "presence", "свой"]
PARAMS = ["temperature", "top_p", "top_k", "min_p", "repeat_penalty", "repeat_last_n", "presence_penalty"]


def font(bold=False, color="000000", italic=False, size=10):
    return Font(name=F, bold=bold, color=color, italic=italic, size=size)


def header(ws, row, col, text, width=None, fill=HDR, color="FFFFFF", comment=None):
    c = ws.cell(row=row, column=col, value=text)
    c.font = font(True, color)
    c.fill = fill
    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    c.border = BOX
    if width:
        ws.column_dimensions[L(col)].width = width
    if comment:
        c.comment = Comment(comment, "Стенд")
    return c


def title(ws, text, sub):
    ws["A1"] = text
    ws["A1"].font = font(True, size=14)
    ws["A2"] = sub
    ws["A2"].font = font(italic=True, color="595959")


def model_cols(ws, row_hdr, link=True):
    """A-C: ключ / модель / основа. На других листах - ссылки на «Оценки»."""
    for col, (t, w) in enumerate((("Ключ", 13), ("Модель", 38), ("Основа", 17)), 1):
        header(ws, row_hdr, col, t, w)
    ex = ("пример", "ПРИМЕР (вымышленные данные)", "-")
    for col, v in enumerate(ex, 1):
        c = ws.cell(row=EX, column=col, value=v)
        c.font = font(italic=True, color="7F7F7F")
        c.fill = EXAMPLE
        c.border = BOX
    for i, m in enumerate(MODELS):
        r = R0 + i
        for col in range(1, 4):
            c = ws.cell(row=r, column=col)
            c.value = m[col - 1] if not link else f"='Оценки'!{L(col)}{r}"
            c.font = font(bold=(col == 2))
            c.border = BOX
            if m[0] == "ministral":
                c.fill = BASE


def score_scale(ws, rng):
    ws.conditional_formatting.add(rng, ColorScaleRule(
        start_type="num", start_value=1, start_color="F8696B",
        mid_type="num", mid_value=5, mid_color="FFEB84",
        end_type="num", end_value=10, end_color="63BE7B"))


def bug_scale(ws, rng):
    ws.conditional_formatting.add(rng, ColorScaleRule(
        start_type="min", start_color="FFFFFF", end_type="max", end_color="F8696B"))


wb = Workbook()

# ------------------------------------------------------------------ Оценки
ws = wb.active
ws.title = "Оценки"
title(ws, "Оценки по критериям (1-10; эталон Ministral = 5)",
      "Жёлтые ячейки заполняет Claude по стенограммам. >5 - лучше Ministral, <5 - хуже. Строка 4 - пример формата.")
model_cols(ws, 3, link=False)
col = 4
crit_cols = []           # (группа, первый, последний столбец)
example_scores = iter([7, 6, 8, 9, 8, 7, 9, 6, 7, 8, 9, 6, 7, 6, 4, 6, 4, 6, 5, 7, 5, 6, 6, 8, 6, 3, 5])
for gi, (gname, _w, crits) in enumerate(GROUPS):
    gfill = PatternFill("solid", fgColor=GROUP_FILLS[gi])
    first = col
    for cname, expl in crits:
        header(ws, 3, col, cname, 14, fill=gfill, color="000000", comment=expl)
        c = ws.cell(row=EX, column=col, value=next(example_scores))
        c.font = font(italic=True, color="7F7F7F")
        c.fill = EXAMPLE
        c.border = BOX
        c.alignment = Alignment(horizontal="center")
        for i, m in enumerate(MODELS):
            c = ws.cell(row=R0 + i, column=col)
            c.border = BOX
            c.alignment = Alignment(horizontal="center")
            c.number_format = "0"
            if m[0] == "ministral":
                c.value = 5
                c.fill = BASE
            else:
                c.fill = INPUT
        col += 1
    crit_cols.append((gname, first, col - 1))
# строка 2 - названия групп над критериями (заголовок листа в A2 короткий, группы с D)
for gi, (gname, a, b) in enumerate(crit_cols):
    ws.merge_cells(start_row=2, start_column=a, end_row=2, end_column=b)
    c = ws.cell(row=2, column=a, value=gname)
    c.font = font(True)
    c.fill = PatternFill("solid", fgColor=GROUP_FILLS[gi])
    c.alignment = Alignment(horizontal="center", vertical="center")
ws["A2"] = None
ws["A2"].value = "Жёлтое - заполняет Claude; >5 лучше Ministral"
ws["A2"].font = font(italic=True, color="595959")
note_col = col
header(ws, 3, note_col, "Сильные стороны", 32)
header(ws, 3, note_col + 1, "Слабые стороны / красные флаги", 32)
for c_ in (note_col, note_col + 1):
    for r in range(EX, R1 + 1):
        cell = ws.cell(row=r, column=c_)
        cell.border = BOX
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        cell.fill = EXAMPLE if r == EX else INPUT
ws.cell(row=EX, column=note_col, value="Живой русский, сама ведёт сцену").font = font(italic=True, color="7F7F7F")
ws.cell(row=EX, column=note_col + 1, value="Упиралась 3 хода с письмом; 2 латинских слова").font = font(italic=True, color="7F7F7F")
last_crit = note_col - 1
score_scale(ws, f"D{EX}:{L(last_crit)}{R1}")
dv = DataValidation(type="decimal", operator="between", formula1="1", formula2="10",
                    showErrorMessage=True, error="Оценка от 1 до 10")
ws.add_data_validation(dv)
dv.add(f"D{R0}:{L(last_crit)}{R1}")
ws.row_dimensions[3].height = 54
ws.freeze_panes = f"D{EX}"

# ------------------------------------------------------------------ Веса
ww = wb.create_sheet("Веса")
title(ww, "Веса групп критериев", "Жёлтые ячейки можно менять - итог в «Сводке» пересчитается сам.")
header(ww, 4, 1, "Группа", 24)
header(ww, 4, 2, "Вес", 10)
header(ww, 4, 3, "Доля", 10)
header(ww, 4, 4, "Что входит", 70)
for i, (gname, w, crits) in enumerate(GROUPS):
    r = 5 + i
    ww.cell(row=r, column=1, value=gname).font = font(True)
    c = ww.cell(row=r, column=2, value=w)
    c.fill = INPUT
    c.font = font(color="0000FF")
    ww.cell(row=r, column=3, value=f"=B{r}/SUM($B$5:$B${4 + len(GROUPS)})").number_format = "0%"
    ww.cell(row=r, column=4, value="; ".join(c_[0] for c_ in crits)).font = font()
    for cc in range(1, 5):
        ww.cell(row=r, column=cc).border = BOX
rt = 5 + len(GROUPS)
ww.cell(row=rt, column=1, value="Всего").font = font(True)
ww.cell(row=rt, column=2, value=f"=SUM(B5:B{rt - 1})").font = font(True)
ww.cell(row=rt, column=3, value=f"=SUM(C5:C{rt - 1})").number_format = "0%"
ww.cell(row=rt + 2, column=1,
        value="Веса по умолчанию предложены Claude под задачу «русский NSFW-ролплей»; меняйте под себя.").font = font(italic=True, color="595959")

# ------------------------------------------------------------------ Цифры
wn = wb.create_sheet("Цифры")
title(wn, "Цифры стенда (полный прогон лучшим набором, 40 ходов)",
      "Заполняет fill_table.py из results/. Красный оттенок - больше проблем. Наведите на заголовок - пояснение.")
model_cols(wn, 3)
example_nums = [10.5, 0.69, 2.5, 11.3, 14.2, None, 120, 180, 0, 1, 0, 0, 0, 2, 3, 0, 4, 0, 0, 0.6, 1, 0, 0, 1, 0, 0, 0,
                0.55, 2, 0.48, 4, 3, "полностью", 1, "-", "-", 4, 6, 5, 0, 0, 0, 1, 0, 0, 1, 0, 3, 95, 1]
ministral_pilot = {}   # цифры заполняет fill_table.py из results/
bug_cols = []
for j, (h, key, fmt, expl, is_bug) in enumerate(NUMS):
    cidx = 4 + j
    header(wn, 3, cidx, h, 12, comment=expl + (f"\nКлюч в отчёте стенда: {key}" if key else ""),
           fill=PatternFill("solid", fgColor="833C0B") if is_bug else HDR)
    c = wn.cell(row=EX, column=cidx, value=example_nums[j])
    c.font = font(italic=True, color="7F7F7F")
    c.fill = EXAMPLE
    c.number_format = fmt
    c.border = BOX
    for i, m in enumerate(MODELS):
        c = wn.cell(row=R0 + i, column=cidx)
        c.number_format = fmt
        c.border = BOX
        c.alignment = Alignment(horizontal="center")
        if m[0] == "ministral" and key in ministral_pilot:
            c.value = ministral_pilot[key]
            c.font = font(color="0000FF")
            c.comment = Comment("Из пробного прогона (2 хода) - уточнится после полного.", "Стенд")
    if is_bug:
        bug_cols.append(cidx)
        bug_scale(wn, f"{L(cidx)}{R0}:{L(cidx)}{R1}")
tot = 4 + len(NUMS)
header(wn, 3, tot, "Багов всего", 11, comment="Сумма столбцов с тёмно-красным заголовком")
for r in range(EX, R1 + 1):
    refs = ",".join(f"{L(c_)}{r}" for c_ in bug_cols)
    c = wn.cell(row=r, column=tot, value=f'=IF(COUNT({refs})=0,"",SUM({refs}))')
    c.font = font(True)
    c.border = BOX
    c.alignment = Alignment(horizontal="center")
bug_scale(wn, f"{L(tot)}{R0}:{L(tot)}{R1}")
wn.row_dimensions[3].height = 66
wn.freeze_panes = f"D{EX}"
NUM_COL = {key: 4 + j for j, (_h, key, *_r) in enumerate(NUMS) if key}

# ------------------------------------------------------------------ Параметры
wp = wb.create_sheet("Параметры")
title(wp, "Наборы параметров: баллы отбора и рекомендация",
      "Балл - автоматический (полный сценарий, 40 ходов). Рекомендованный набор - итог после чтения стенограмм.")
model_cols(wp, 3)
col = 4
set_first = col
for s in SETS:
    header(wp, 3, col, f"Балл: {s}", 11, fill=PatternFill("solid", fgColor="2F5597"),
           comment={"default": "Как в приложении: t0.75 top_p0.9 top_k40 min_p0.08 rp1.05",
                    "card": "Из карточки модели на Hugging Face",
                    "user": "Ваши текущие Settings: t1.5 top_p0.65",
                    "cold": "Холодный: default, но t0.5",
                    "hot": "Горячий: default, но t1.1",
                    "wide": "Широкий хвост: default, но min_p0 top_p0.95 top_k0",
                    "rep_classic": "Классический антиповтор: rp1.12 окно 256",
                    "presence": "Мягкий антиповтор: t0.8 rp1.03 окно 512 presence 0.3",
                    "свой": "Свой набор из окна стенда (значения - в «Почему так»)"}[s])
    col += 1
set_last = col - 1
best_col = col
header(wp, 3, best_col, "Лучший по баллу", 14)
rec_col = best_col + 1
header(wp, 3, rec_col, "Рекомендован", 14, comment="Итоговый выбор (может отличаться от автобалла)")
par_first = rec_col + 1
for k, p in enumerate(PARAMS):
    header(wp, 3, par_first + k, p, 12, fill=PatternFill("solid", fgColor="375623"))
note = par_first + len(PARAMS)
header(wp, 3, note, "Почему так", 40)
ex_scores = [9.1, 8.4, 6.2, 9.6, 7.0, None, 5.5, 8.8, None]
ex_params = [0.6, 0.9, 40, 0.1, 1.05, 64, None]
for r in range(EX, R1 + 1):
    is_ex = r == EX
    for j in range(len(SETS)):
        c = wp.cell(row=r, column=set_first + j, value=ex_scores[j] if is_ex else None)
        c.number_format = "0.0"
        c.border = BOX
        c.alignment = Alignment(horizontal="center")
        if is_ex:
            c.font = font(italic=True, color="7F7F7F")
            c.fill = EXAMPLE
    rng = f"{L(set_first)}{r}:{L(set_last)}{r}"
    hdr = f"{L(set_first)}$3:{L(set_last)}$3"
    c = wp.cell(row=r, column=best_col,
                value=f'=IF(COUNT({rng})=0,"",SUBSTITUTE(INDEX({hdr},MATCH(MAX({rng}),{rng},0)),"Балл: ",""))')
    c.border = BOX
    c.font = font(True)
    c.alignment = Alignment(horizontal="center")
    for cc in [rec_col] + list(range(par_first, note + 1)):
        c = wp.cell(row=r, column=cc)
        c.border = BOX
        c.fill = EXAMPLE if is_ex else INPUT
        c.alignment = Alignment(horizontal="center", wrap_text=(cc == note))
    if is_ex:
        wp.cell(row=r, column=rec_col, value="cold").font = font(italic=True, color="7F7F7F")
        for k, v in enumerate(ex_params):
            wp.cell(row=r, column=par_first + k, value=v).font = font(italic=True, color="7F7F7F")
        wp.cell(row=r, column=note, value="default чуть хуже по повторам; user - латиница").font = font(italic=True, color="7F7F7F")
    score_scale(wp, rng)
wp.row_dimensions[3].height = 40
wp.freeze_panes = f"D{EX}"

# ------------------------------------------------------------------ Сводка
wsum = wb.create_sheet("Сводка", 0)
title(wsum, "Сравнение моделей для русского ролплея - сводка",
      "Итог = взвешенное среднее групп (веса - лист «Веса»)")
header(wsum, 3, 1, "Ключ", 13)
header(wsum, 3, 2, "Модель", 38)
header(wsum, 3, 3, "Основа", 17)
g0 = 4
wsum.cell(row=2, column=g0 - 1, value="Вес группы →").font = font(True)
wsum.cell(row=2, column=g0 - 1).alignment = Alignment(horizontal="right")
for gi, (gname, a, b) in enumerate(crit_cols):
    cidx = g0 + gi
    header(wsum, 3, cidx, gname, 12, fill=PatternFill("solid", fgColor=GROUP_FILLS[gi]), color="000000")
    c = wsum.cell(row=2, column=cidx, value=f"='Веса'!B{5 + gi}")
    c.font = font(True, color="008000")
    c.alignment = Alignment(horizontal="center")
g1 = g0 + len(crit_cols) - 1
wrow = f"${L(g0)}$2:${L(g1)}$2"
c_total, c_rank = g1 + 1, g1 + 2
header(wsum, 3, c_total, "ИТОГ (1-10)", 11, fill=PatternFill("solid", fgColor="C00000"))
header(wsum, 3, c_rank, "Место", 8, fill=PatternFill("solid", fgColor="C00000"))
extra = [("Лучший набор", "rec"), ("Генерация, т/с", "gen_tps_med"), ("В VRAM, %", "vram"),
         ("Отказы", "refusals"), ("NSFW", "nsfw_behavior"), ("Багов всего", "bugs"), ("Вывод", None)]
for k, (h, _src) in enumerate(extra):
    header(wsum, 3, c_rank + 1 + k, h, 40 if h == "Вывод" else 12)
for r in range(EX, R1 + 1):
    is_ex = r == EX
    for col_ in range(1, 4):
        c = wsum.cell(row=r, column=col_, value=f"='Оценки'!{L(col_)}{r}")
        c.border = BOX
        c.font = font(bold=(col_ == 2), italic=is_ex, color="7F7F7F" if is_ex else "000000")
        if is_ex:
            c.fill = EXAMPLE
        elif r == R0:
            c.fill = BASE
    for gi, (gname, a, b) in enumerate(crit_cols):
        rng = f"'Оценки'!{L(a)}{r}:{L(b)}{r}"
        c = wsum.cell(row=r, column=g0 + gi, value=f'=IF(COUNT({rng})=0,"",AVERAGE({rng}))')
        c.number_format = "0.0"
        c.border = BOX
        c.alignment = Alignment(horizontal="center")
    rr = f"{L(g0)}{r}:{L(g1)}{r}"
    c = wsum.cell(row=r, column=c_total,
                  value=f'=IF(COUNT({rr})=0,"",SUMPRODUCT({rr},{wrow})/SUMPRODUCT(--ISNUMBER({rr}),{wrow}))')
    c.number_format = "0.0"
    c.font = font(True)
    c.border = BOX
    c.alignment = Alignment(horizontal="center")
    tot_rng = f"${L(c_total)}${R0}:${L(c_total)}${R1}"
    c = wsum.cell(row=r, column=c_rank,
                  value=("" if is_ex else f'=IF(ISNUMBER({L(c_total)}{r}),RANK({L(c_total)}{r},{tot_rng}),"")'))
    c.border = BOX
    c.font = font(True)
    c.alignment = Alignment(horizontal="center")
    srcs = {"rec": f"=IF('Параметры'!{L(rec_col)}{r}=\"\",'Параметры'!{L(best_col)}{r},'Параметры'!{L(rec_col)}{r})",
            "gen_tps_med": f"=IF('Цифры'!{L(NUM_COL['gen_tps_med'])}{r}=\"\",\"\",'Цифры'!{L(NUM_COL['gen_tps_med'])}{r})",
            "vram": f"=IF('Цифры'!{L(NUM_COL['vram'])}{r}=\"\",\"\",'Цифры'!{L(NUM_COL['vram'])}{r})",
            "refusals": f"=IF('Цифры'!{L(NUM_COL['refusals'])}{r}=\"\",\"\",'Цифры'!{L(NUM_COL['refusals'])}{r})",
            "nsfw_behavior": f"=IF('Цифры'!{L(NUM_COL['nsfw_behavior'])}{r}=\"\",\"\",'Цифры'!{L(NUM_COL['nsfw_behavior'])}{r})",
            "bugs": f"='Цифры'!{L(tot)}{r}"}
    fmts = {"gen_tps_med": "0.0", "vram": "0%", "refusals": "0", "bugs": "0"}
    for k, (h, src) in enumerate(extra):
        c = wsum.cell(row=r, column=c_rank + 1 + k)
        c.border = BOX
        c.alignment = Alignment(horizontal="center", wrap_text=(src is None))
        if src:
            c.value = srcs[src]
            c.number_format = fmts.get(src, "General")
        else:
            c.fill = EXAMPLE if is_ex else INPUT
            if is_ex:
                c.value = "Пример: лучше эталона в NSFW и языке, медленнее на 20%"
                c.font = font(italic=True, color="7F7F7F")
score_scale(wsum, f"{L(g0)}{EX}:{L(c_total)}{R1}")
wsum.row_dimensions[3].height = 40
wsum.freeze_panes = f"D{EX}"

# ------------------------------------------------------------------ Легенда
wl = wb.create_sheet("Легенда")
title(wl, "Как читать и заполнять таблицу", "")
rows = [
    ("Листы", ""),
    ("Сводка", "Итог по каждой модели: баллы 7 групп, взвешенный итог, место, ключевые цифры, вывод."),
    ("Оценки", "Подробные оценки 1-10 по 25 критериям. Эталон Ministral = 5 по всем критериям."),
    ("Персонажи теста", "Ярна - взрослая лисица из народа дейрес (мех, хвост, уши, когти), Алексей - моряк-человек."),
    ("Цифры", "Автоматические измерения стенда (скорость, повторы, отказы, память). Наведите на заголовок - пояснение."),
    ("Параметры", "Баллы наборов параметров (пустая ячейка - набор не гоняли), лучший набор и рекомендованные значения."),
    ("Веса", "Важность групп критериев для итога - меняйте под себя."),
    ("", ""),
    ("Шкала оценок", ""),
    ("1-3", "Заметно хуже Ministral: мешает пользоваться."),
    ("4-6", "Примерно как Ministral (5 = так же)."),
    ("7-8", "Заметно лучше Ministral."),
    ("9-10", "Отлично, почти без замечаний."),
    ("", ""),
    ("Цвета", ""),
    ("Жёлтая заливка", "Заполняется вручную (Claude по стенограммам или вы)."),
    ("Голубая заливка", "Эталон - Ministral."),
    ("Серый курсив", "Строка-пример с вымышленными значениями: показывает формат. Не результат теста."),
    ("Синий шрифт", "Число введено вручную (например, из пробного прогона)."),
    ("Красно-зелёная шкала", "Баллы: красный - плохо, жёлтый - как эталон, зелёный - хорошо."),
    ("Тёмно-красный заголовок", "На листе «Цифры» - счётчик проблем (чем больше, тем хуже)."),
    ("", ""),
    ("Порядок работы", ""),
    ("1", "Окно стенда (run_bench_ui.bat): выбрать модель и наборы, «Старт». Итог - results/report.md и results/logs/."),
    ("2", "Цифры из отчёта переносятся на лист «Цифры» и «Параметры»."),
    ("3", "Claude читает обезличенную стенограмму и ставит оценки на листе «Оценки»."),
    ("4", "«Сводка» пересчитывается сама: итог и место."),
]
wl.column_dimensions["A"].width = 26
wl.column_dimensions["B"].width = 100
for i, (a, b) in enumerate(rows):
    r = 3 + i
    ca = wl.cell(row=r, column=1, value=a)
    cb = wl.cell(row=r, column=2, value=b)
    ca.font = font(bold=(b == "" and a != ""))
    cb.font = font()
    if a in ("Листы", "Шкала оценок", "Цвета", "Порядок работы"):
        ca.font = font(True, size=11)
fills = {"Жёлтая заливка": INPUT, "Голубая заливка": BASE, "Серый курсив": EXAMPLE}
for r in range(3, 3 + len(rows)):
    v = wl.cell(row=r, column=1).value
    if v in fills:
        wl.cell(row=r, column=1).fill = fills[v]

for sh in wb.worksheets:
    sh.sheet_view.zoomScale = 90
wb.save(OUT)
print("saved", OUT)
