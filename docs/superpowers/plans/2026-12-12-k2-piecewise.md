# K2 Piecewise Scale Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Рассчитать для 17 ЗНОП уточненный непрерывный `K2` с опорными точками 0/15/60/90 минут и сохранить исходную интервальную шкалу как сценарий сравнения.

**Architecture:** Новый модуль `indicators.py` содержит чистые функции коэффициентов и формирование CSV из существующего `accessibility_times.csv`. Проверки добавляются в принятый проектом `run_pipeline.py self-check`; новых зависимостей и тестового фреймворка не требуется.

**Tech Stack:** Python 3, стандартная библиотека `csv/json/math/pathlib`, существующие `read_csv/write_csv`.

**Spec:** `docs/superpowers/specs/2026-12-12-k2-piecewise-design.md`

## Global Constraints

- Опорные точки основной шкалы: `(0; 1,00)`, `(15; 0,90)`, `(60; 0,75)`, `(90; 0,60)`; после 90 минут `K2 = 0,60`.
- Доступность остается GTFS с пешеходными участками; автомобильный сценарий не используется.
- Отсутствующие и некорректные времена не заменяются выдуманными значениями.
- Исходные файлы в `data/raw` не изменяются.
- Commit/push не выполняются без отдельного явного запроса пользователя.

## Review Focus

- Пропуск, NaN, бесконечность или отрицательное время: ожидается пустой `K2` и `missing_reason`; проверка в Task 1 и Task 2.
- Границы 0, 15, 60 и 90 минут: ожидаются непрерывные опорные значения без скачков; проверка в Task 1.
- Строка со статусом, отличным от `ok`: ожидается пропуск даже при наличии числа; проверка в Task 2.
- Смешанные идентификаторы, включая `36-13-8` и родительский `3076`: ожидается сохранение всех 17 строк без деления объекта; проверка в Task 2.
- Исходная шкала: ожидается отдельное поле сценария без подмены основного `K2`; проверка границ в Task 1 и выходных столбцов в Task 2.

---

### Task 1: Чистые функции K2

**Files:**
- Create: `src/znop_priority/indicators.py`
- Create: `config/indicators.json`
- Modify: `run_pipeline.py:156-182`

**Interfaces:**
- Consumes: `travel_minutes` в минутах; anchors как `list[list[float]]` из JSON.
- Produces: `k2_piecewise(travel_minutes: float | None, anchors: list[list[float]]) -> float | None`; `k2_interval(travel_minutes: float | None) -> float | None`.

- [ ] **Step 1: Write the failing test**

Добавить `indicators_self_check()` и его вызов в общий `self-check`. Проверить опорные точки `0=1,00`, `15=0,90`, `60=0,75`, `90=0,60`, `120=0,60`; середины `7,5=0,95`, `37,5=0,825`, `75=0,675`; монотонность на сетке 0–120 с шагом 0,5; `None`, NaN, бесконечность и отрицательное время дают `None`. Для исходной шкалы проверить `15=1,00`, `60=0,90`, `90=0,75`, `90,0001=0,60`.

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python run_pipeline.py self-check`
Expected: FAIL с `ModuleNotFoundError: src.znop_priority.indicators` до реализации модуля.

- [ ] **Step 3: Implement the K2 functions and anchors**

Создать `config/indicators.json` с `k2_piecewise_anchors = [[0,1.0],[15,0.9],[60,0.75],[90,0.6]]`. Реализовать линейную интерполяцию соседних anchors, плато после последней точки и `k2_interval` по исходным правилам НИР-3. Невалидное время возвращает `None`.

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python run_pipeline.py self-check`
Expected: все прежние PASS и новый `PASS: K2 anchors, continuity, monotonicity, missing values and original scenario`.

### Task 2: CSV пилота и методическая фиксация

**Files:**
- Modify: `src/znop_priority/indicators.py`
- Modify: `run_pipeline.py:172-213`
- Modify: `README.md`
- Modify: `AGENTS.md`
- Modify: `data/data_dictionary.csv`
- Modify: `outputs/spatial_inputs_protocol.md`
- Create: `data/processed/k2_values.csv`

**Interfaces:**
- Consumes: функции Task 1 и `data/processed/accessibility_times.csv`.
- Produces: `run_k2(config, root) -> dict`; CSV `znop_id,travel_minutes,k2,k2_original,k2_status,missing_reason`; CLI `.venv/bin/python run_pipeline.py k2`.

- [ ] **Step 1: Extend the failing test**

До реализации `run_k2` добавить проверки: 17 строк и исходные ID; 17 уникальных основных значений; минимум `0,7720048490701293`, максимум `0,8880300119993776`; у всех пилотных строк `k2_original=0,9`. Отдельно вызвать `run_k2` с `tempfile.TemporaryDirectory`, минимальной копией конфигурации и одной строкой `travel_time_status != ok`: ожидаются пустые коэффициенты и заполненный `missing_reason`.

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python run_pipeline.py self-check`
Expected: FAIL из-за отсутствующего `run_k2` или `data/processed/k2_values.csv`.

- [ ] **Step 3: Implement the CSV command**

Добавить `run_k2(config, root)` и CLI-команду `k2`. Читать только строки `travel_time_status=ok` как рассчитанные; для остальных сохранять ID и фиксировать причину пропуска. Не округлять сохраняемые значения.

- [ ] **Step 4: Run the real calculation and checks**

Run: `.venv/bin/python run_pipeline.py k2 && .venv/bin/python run_pipeline.py self-check && .venv/bin/python -m py_compile run_pipeline.py src/znop_priority/*.py`
Expected: 17 записей, все самопроверки PASS, компиляция без ошибок.

- [ ] **Step 5: Update method documentation**

Зафиксировать три формулы и скорости снижения, ожидаемый диапазон пилота, исходный сценарий и команду воспроизведения. Обновить словарь полей CSV и правило `K2` в `AGENTS.md`.

- [ ] **Step 6: Review the final diff**

Run: `git diff --check && git status --short --branch`
Expected: отсутствие whitespace-ошибок; только предусмотренные изменения текущей и следующих итераций, без commit/push.
