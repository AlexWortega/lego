---
name: lego
description: Design and check digital LEGO models from a text brief, a set inventory, or an existing LDraw file. Use for brick selection, step-by-step builds, rendered previews, and Technic linkage checks.
---

# Сборка LEGO

Команда `lego`, пакет `brickwork` и примеры находятся рядом с этим файлом. Если каталога `data/catalog.sqlite` ещё нет, запусти `./lego sync` из папки скилла. Нужны uv и Python 3.11. Для `preview` нужен компилятор C, для `build --render` — Blender.

Работая в папке модели, вызывай `lego` по полному пути к команде скилла. Для `build` укажи `--out` в папке проекта. Чтобы запустить отдельный генератор, импортирующий `brickwork.draft`, используй `PYTHONPATH="$skill_dir" "$skill_dir/.venv/bin/python" design.py`, где `skill_dir` — каталог этого файла.

- **Из выбранных наборов.** Найди детали через `lego parts` и `lego inventory --set … --usable`. Посмотри установочные точки сложных деталей через `lego part НОМЕР --connectors`. Цвета для инвентаря задаются по Rebrickable. В [примере маяка](examples/lighthouse.py) высота в `stock.place` задана в пластинах, поворот — в четвертях оборота. Для послойной формы используй [пример пингвина](examples/penguin.json).
- **Из любых деталей.** Запроси формы вместе через `lego palette 'wedge plate' 'curved slope' 3001`. Бери LDraw ID и цвета из результата. В `Draft.add(part, color, x, z, base, yaw)` центр задан в шипах, основание — в пластинах, поворот — в градусах. Для боковых и шарнирных соединений сверь разъёмы.
- **Проверка и выдача.** Выполни `lego check DESIGN --set … --format summary`. Для сохранённой папки используй `lego check ПАПКА` — ведомость рядом с моделью задаёт версии и количество наборов. Флаг `--order` проверяет присоединение каждой детали к предыдущей сборке. Исправь указанные конфликты, затем выполни `lego build DESIGN --set … --render --out ПАПКА --format summary` и просмотри PNG. Укажи использованные наборы и результаты проверки.
- **Доработка формы.** Из папки модели выполни `lego preview candidate.ldr --save draft`, просмотри четыре ракурса и прими версию через `lego keep draft`. Сохраняй изменения под новыми именами. Для выбранной версии выполни `lego inspect model.ldr --issues 4`.
- **Technic.** Проверь механизм через `lego mechanism candidate.ldr --compact`, затем повтори проверку после установки в раму. Через `lego connections model.ldr` проверь связность кузова и крепления. Для привода V8 отдельно посмотри число движущихся поршней и `crank_to_both_tyres`.

[Справочник CLI](README.md) описывает выбор коробок, ведомости и поиск референсов Mecabricks. [Руководство по бенчмарку](tools/bench/README.md) описывает запуск и оценку агента.
