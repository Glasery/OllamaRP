"""
Очередь «тихих задач»: скрытые запросы после реплики, пока пользователь читает.
Без GUI и сети (тестируется отдельно); запуск и запись результатов - gui.App (`_quiet_*`).

Зачем (разбор tools/HIDDEN_REQUESTS_ANALYSIS.md): раньше память диалога и
динамическая память собирались ВНУТРИ запроса реплики - раз в N ходов «Отправить»
ждала 20-30 с; учёт одежды жил в своём потоке со своими правилами. Теперь:

- после реплики задачи идут ПО ОДНОЙ, одним потоком, в порядке ORDER;
- новый ход прерывает текущую задачу; её результат не записывается (всё
  считается на копиях и записывается целиком, в главном потоке), остальное
  подождёт следующей реплики;
- если сводку памяти откладывали слишком долго (fold_overdue), она собирается
  ПЕРЕД репликой, как раньше: запрос реплики не должен разрастаться;
- одну и ту же задачу в одном и том же состоянии не повторяем (attempt_key):
  сбой не превращается в бесконечный цикл, повтор - после следующей реплики.

Эмоция сюда не входит: она нужна сразу (картинка меняется вместе с репликой) и
стоит ~1 с; её поток идёт первым, остальные скрытые запросы ждут его.
"""
from prompt_builder import digest_boundary

# порядок: дешёвое и нужное к следующей реплике - раньше
ORDER = ("wardrobe", "fold", "dyn")
OVERDUE_BOUNDARIES = 2       # сводка памяти отстала на столько рубежей - собрать перед репликой


def fold_due(history_len: int, digested_upto: int, n_turns: int) -> bool:
    """Пора собрать сводку: пройден рубеж, которого ещё нет в памяти."""
    return n_turns > 0 and digest_boundary(history_len, n_turns) > digested_upto


def fold_overdue(history_len: int, digested_upto: int, n_turns: int) -> bool:
    """Сводку откладывали слишком долго (её прерывали новыми ходами): не собрано
    OVERDUE_BOUNDARIES и больше рубежей - собрать до запроса реплики."""
    if n_turns <= 0:
        return False
    return digest_boundary(history_len, n_turns) - digested_upto >= OVERDUE_BOUNDARIES * 2 * n_turns


def fold_span(history_len: int, digested_upto: int, n_turns: int):
    """Какой кусок истории сворачивать следующим: (начало, конец) или None.
    Один запрос - не больше N ходов, как и раньше."""
    if not fold_due(history_len, digested_upto, n_turns):
        return None
    boundary = digest_boundary(history_len, n_turns)
    return digested_upto, min(digested_upto + max(2, 2 * n_turns), boundary)


def attempt_key(kind: str, *state) -> tuple:
    """Ключ попытки: та же задача в том же состоянии второй раз не запускается."""
    return (kind, *state)


def pick(due: dict, forced: bool = False):
    """Следующая задача из готовых (due: {вид: True/False}). При сборке перед
    репликой (forced) - только сводка памяти."""
    for kind in ORDER:
        if due.get(kind) and (not forced or kind == "fold"):
            return kind
    return None
