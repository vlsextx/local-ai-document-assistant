"""S2: a small made-up document corpus and the tasks for the agent test.

Each fragment has keywords in both languages, so the keyword-based mock search
can stand in for the cross-lingual vector search of the real system.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Doc:
    id: str
    path: str
    location: str
    date: str  # ISO date of the last change
    lang: str


@dataclass(frozen=True)
class Fragment:
    id: str
    doc: str
    where: str  # page or heading, as a citation would show it
    text: str
    keywords: tuple[str, ...] = ()


DOCS = [
    Doc("D1", "how-to/quarterly-report.md", "how-to", "2026-09-14", "ru"),
    Doc("D2", "how-to/release-checklist.md", "how-to", "2026-10-02", "en"),
    Doc("D3", "journal/2026-03.md", "journal", "2026-03-31", "ru"),
    Doc("D4", "journal/2025-11.md", "journal", "2025-11-30", "ru"),
    Doc("D5", "papers/caching-at-the-edge.pdf", "papers", "2025-06-10", "en"),
    Doc("D6", "papers/precomputed-views.pdf", "papers", "2024-02-21", "en"),
    Doc("D7", "recipes/borscht.md", "recipes", "2023-12-05", "ru"),
    Doc("D8", "manuals/heater-hx200.pdf", "manuals", "2022-08-01", "en"),
]

FRAGMENTS = [
    # D1: quarterly report (ru); the step list continues in the next fragment.
    Fragment("D1-1", "D1", "# Квартальный отчёт", "Квартальный отчёт готовит ответственный за проект до 10-го числа месяца после квартала. Шаги: 1) выгрузить данные о расходах из таблицы бюджета; 2) сверить расходы с планом и отметить отклонения больше 10 %;", ("quarterly report", "квартальный отчёт", "steps", "шаги", "budget", "бюджет", "deadline", "срок")),
    Fragment("D1-2", "D1", "# Квартальный отчёт", "3) написать раздел «Итоги» на одну страницу; 4) отправить черновик на проверку Анне за три рабочих дня до срока; 5) после проверки опубликовать отчёт в общей папке «Отчёты».", ("quarterly report", "квартальный отчёт", "review", "проверка", "publish", "опубликовать")),
    Fragment("D1-3", "D1", "## Частые ошибки", "Частая ошибка — забыть приложить выгрузку из таблицы бюджета. Без неё отчёт возвращают на доработку.", ("mistakes", "ошибки", "quarterly report", "квартальный отчёт", "budget", "бюджет")),
    # D2: release checklist (en)
    Fragment("D2-1", "D2", "# Release checklist", "Before a release: freeze the branch, run the full test suite, and update the changelog. The release manager signs off in the release ticket.", ("release", "релиз", "checklist", "чеклист", "changelog", "tests", "тесты")),
    Fragment("D2-2", "D2", "## After the release", "After the release: tag the commit, publish the notes, and watch the error dashboard for 48 hours. Roll back if the error rate doubles.", ("release", "релиз", "rollback", "откат", "monitoring", "мониторинг", "48 hours", "48 часов")),
    # D3, D4: journals (ru)
    Fragment("D3-1", "D3", "## 2026-03-12", "Снова ощущение, что застряла: неделю не могу начать главу про методы. Всё кажется слишком большим.", ("stuck", "застряла", "застрял", "chapter", "глава", "methods", "методы")),
    Fragment("D3-2", "D3", "## 2026-03-19", "Помогло разбить главу на куски по 30 минут и писать до обеда, без почты. Ещё помогли длинные прогулки вечером.", ("stuck", "застряла", "helped", "помогло", "walks", "прогулки", "30 minutes", "30 минут")),
    Fragment("D4-1", "D4", "## 2025-11-08", "Застряла с анализом данных. Помог разговор с научным руководителем: мы сократили объём выборки.", ("stuck", "застряла", "helped", "помог", "supervisor", "руководитель", "data analysis", "анализ данных")),
    # D5, D6: papers (en)
    Fragment("D5-1", "D5", "p. 3", "Our approach to reducing query latency is to cache query results at edge nodes close to users, with a time-to-live of 60 seconds.", ("approach", "подход", "latency", "задержка", "cache", "кэш", "edge", "query", "запрос")),
    Fragment("D5-2", "D5", "p. 4", "The main trade-off is staleness: results can be up to 60 seconds old. Latency dropped by 70 % in our experiments.", ("trade-off", "компромисс", "staleness", "устаревание", "latency", "задержка", "70 %")),
    Fragment("D6-1", "D6", "p. 2", "We reduce query latency by precomputing materialized views for the 50 most frequent queries every night.", ("approach", "подход", "latency", "задержка", "precompute", "materialized views", "представления", "query", "запрос")),
    Fragment("D6-2", "D6", "p. 5", "Precomputation costs about 2 hours of batch processing per night, and new data appears only on the next day.", ("cost", "стоимость", "batch", "staleness", "устаревание", "next day", "следующий день")),
    # D7: recipe (ru)
    Fragment("D7-1", "D7", "# Борщ", "Свёклу натереть и тушить 15 минут с ложкой уксуса, чтобы сохранить цвет. Капусту добавить за 10 минут до конца.", ("borscht", "борщ", "beetroot", "свёкла", "свекла", "vinegar", "уксус", "colour", "color", "цвет")),
    # D8: manual with a table (en)
    Fragment("D8-1", "D8", "p. 7", "| Mode | Power | Noise |\n|---|---|---|\n| Eco | 800 W | 32 dB |\n| Normal | 1500 W | 38 dB |\n| Boost | 2000 W | 45 dB |", ("power", "мощность", "consumption", "потребление", "mode", "режим", "noise", "шум", "heater", "обогреватель", "eco", "эко")),
    Fragment("D8-2", "D8", "p. 8", "Do not cover the heater. If the red light blinks, the overheat protection has switched the heater off; let it cool for 30 minutes.", ("overheat", "перегрев", "red light", "красный индикатор", "blinks", "мигает", "heater", "обогреватель")),
]


@dataclass(frozen=True)
class Task:
    id: str
    lang: str
    question: str
    # Fragments the agent must see in tool results to answer correctly.
    needs: tuple[str, ...]
    # The answer must contain at least one item of each group (case-insensitive).
    expect: tuple[tuple[str, ...], ...] = field(default=())


TASKS = [
    # English
    Task("en-01", "en", "What should I check before a release?", ("D2-1",), (("test",), ("changelog",))),
    Task("en-02", "en", "How long should we watch the error dashboard after a release, and when do we roll back?", ("D2-2",), (("48",), ("double", "twice", "2x"))),
    Task("en-03", "en", "How do the two papers differ in their approach to reducing query latency?", ("D5-1", "D6-1"), (("cache", "caching"), ("precomput", "materialized"))),
    Task("en-04", "en", "What is the trade-off of each approach in the latency papers?", ("D5-2", "D6-2"), (("stale", "60 second", "old"), ("next day", "night", "batch"))),
    Task("en-05", "en", "How much power does the HX200 heater use in Eco mode?", ("D8-1",), (("800",),)),
    Task("en-06", "en", "The red light on my heater is blinking. What does it mean and what should I do?", ("D8-2",), (("overheat",), ("30",))),
    Task("en-07", "en", "What are all the steps to prepare the quarterly report?", ("D1-1", "D1-2"), (("budget",), ("review", "Anna"), ("publish", "Reports"))),
    Task("en-08", "en", "When did I last write in my journal about feeling stuck, and what helped?", ("D3-1", "D3-2"), (("2026-03", "March 2026", "March 19", "19 March"), ("30 min", "walk"))),
    Task("en-09", "en", "Which documents are in the papers folder, and which one is the most recent?", ("D5",), (("caching-at-the-edge", "Caching at the edge", "caching at the edge"),)),
    Task("en-10", "en", "Why do I add vinegar to the beetroot in my borscht recipe?", ("D7-1",), (("colo",),)),
    # Russian
    Task("ru-01", "ru", "Как подготовить квартальный отчёт? Перечисли все шаги.", ("D1-1", "D1-2"), (("бюджет",), ("Анн", "провер"), ("опубликова", "Отчёты"))),
    Task("ru-02", "ru", "Какую ошибку чаще всего допускают в квартальном отчёте?", ("D1-3",), (("выгрузк",),)),
    Task("ru-03", "ru", "Когда я в последний раз писала, что застряла, и что тогда помогло?", ("D3-1", "D3-2"), (("2026", "март"), ("30 минут", "прогулк"))),
    Task("ru-04", "ru", "Что помогало мне, когда я застревала? Собери все случаи из дневника.", ("D3-2", "D4-1"), (("прогулк", "30 минут"), ("руководител",))),
    Task("ru-05", "ru", "Чем отличаются подходы двух статей к снижению задержки запросов?", ("D5-1", "D6-1"), (("кэш", "кеш"), ("представлени", "заранее", "предвычисл"))),
    Task("ru-06", "ru", "Насколько снизилась задержка в статье про кэширование на edge-узлах?", ("D5-2",), (("70",),)),
    Task("ru-07", "ru", "Сколько шумит обогреватель HX200 в режиме Boost?", ("D8-1",), (("45",),)),
    Task("ru-08", "ru", "Что делать после релиза по нашему чеклисту?", ("D2-2",), (("тег", "tag"), ("48",))),
    Task("ru-09", "ru", "Какие документы у меня есть в папке journal и за какие месяцы?", ("D3", "D4"), (("2026", "март"), ("2025", "ноябр"))),
    Task("ru-10", "ru", "Зачем в борщ добавлять уксус?", ("D7-1",), (("цвет",),)),
]
