"""S3: passages and queries for the cross-lingual check.

Ten English passages with Russian queries and ten Russian passages with English queries,
on distinct but sometimes close topics. Query i targets passage i of the other language.
"""

EN_PASSAGES = [
    "To renew a passport, submit the application form, two recent photos and the old passport at least three months before it expires.",
    "The dishwasher must be descaled every month: run an empty cycle with citric acid at 60 degrees.",
    "Sourdough bread needs a long cold fermentation: leave the dough in the fridge for 12 to 18 hours before baking.",
    "Our backup policy keeps daily snapshots for two weeks and monthly snapshots for one year, stored on a separate disk.",
    "Tomato seedlings are hardened off for a week before planting outside, by leaving them on the balcony for a few hours a day.",
    "New employees get access to the internal wiki on their first day; the team lead adds them to the right groups.",
    "The bicycle chain should be cleaned and oiled every 300 kilometres, and more often after riding in the rain.",
    "In the experiment, participants who slept less than six hours made twice as many errors in the memory task.",
    "Invoices are paid within 30 days of receipt; urgent payments need approval from the finance director.",
    "To reduce noise in the bedroom, we installed double-glazed windows and a heavy curtain.",
]
RU_QUERIES = [
    "Когда и с какими документами подавать на замену паспорта?",
    "Как удалить накипь в посудомоечной машине?",
    "Сколько времени тесто для хлеба на закваске должно стоять в холодильнике?",
    "Как долго хранятся резервные копии?",
    "Как закаливать рассаду помидоров перед высадкой?",
    "Когда новый сотрудник получает доступ к внутренней вики?",
    "Как часто смазывать велосипедную цепь?",
    "Как недосып влияет на память по результатам эксперимента?",
    "В какой срок оплачиваются счета?",
    "Что сделали, чтобы в спальне было тише?",
]
RU_PASSAGES = [
    "Для оформления отпуска заявление подают руководителю не позднее чем за две недели; отпуск больше 14 дней согласует директор.",
    "Кота нужно прививать раз в год; перед прививкой за 10 дней дают средство от глистов.",
    "Огурцы поливают тёплой водой вечером, не на листья, а под корень, два-три раза в неделю.",
    "Пароль к рабочей почте меняется каждые 90 дней и должен содержать не менее 12 символов.",
    "Для варенья из клубники ягоды засыпают сахаром на ночь, а утром варят три раза по пять минут.",
    "Совещание команды проходит по вторникам в 10 утра; повестку присылают накануне до 18 часов.",
    "Зимние шины ставят, когда средняя температура опускается ниже плюс семи градусов.",
    "В исследовании ученики, которые читали вслух, запоминали на треть больше новых слов.",
    "Командировочные расходы возмещают по авансовому отчёту с чеками в течение пяти рабочих дней.",
    "Чтобы в квартире не было сыро, мы поставили приточный клапан и стали проветривать дважды в день.",
]
EN_QUERIES = [
    "How far in advance must a vacation request be submitted?",
    "How often does the cat need vaccinations?",
    "How should cucumbers be watered?",
    "How often must the work email password be changed?",
    "How is strawberry jam cooked?",
    "When is the team meeting and when is the agenda sent?",
    "When should winter tyres be put on?",
    "Does reading aloud help students remember new words?",
    "How are business trip expenses reimbursed?",
    "What did we do against dampness in the flat?",
]
