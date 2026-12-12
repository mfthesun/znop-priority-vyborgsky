# Final Indicators Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Получить полный расчет 18 сценарных строк ЗНОП, чувствительность, научные выходы и опубликовать воспроизводимый проект в приватном GitHub-репозитории с PR.

**Architecture:** Расширить `indicators.py` чистыми функциями и расчетом из сохраненных GeoPackage/CSV. Отдельные модули отвечают за чувствительность и экспорт; проверки остаются в `run_pipeline.py self-check`. Исходники в `data/raw` не публикуются.

**Tech Stack:** Python, GeoPandas/Shapely, pandas/NumPy/SciPy, openpyxl, Matplotlib, существующий CLI, gh.

**Spec:** `docs/superpowers/specs/2026-12-12-final-indicators-design.md`

## Global Constraints

- Синтетический `F=5` только для 3214, 3022, 3023, 3092, 36-13-8; обязательные `synthetic_flag` и `synthetic_method`, отдельный `rank_observed`.
- Для 3076 один полигон и два сценария без усреднения или деления.
- `G` использует union ЗНОП в 500-метровом буфере, коэффициент 0,75 и норматив 12 м²/чел; пропуски не заменяются нулями.
- `P=(0,80V+0,20G)K1K2`; автомобильный сценарий не используется.
- Публикация только после green self-check и независимого review; репозиторий приватный; без raw и секретов.

## Review Focus

- Перекрывающиеся и составные полигоны: union предотвращает двойной счет; аналитический тест Task 1.
- Нулевое население или пустая геометрия: `G/P` и причина пропуска вместо деления на ноль; тест Task 1.
- Синтетические строки: нельзя принять за натурные; проверка пяти ID, медианы и двух рейтингов Task 1.
- Дублированный 3076: 18 табличных строк и 17 картографических полигонов; проверка Task 3.
- Формулы XLSX и визуальные выходы: пересчет LibreOffice и открытие PNG, проверка Task 3.

---

### Task 1: Реестр ОКН и базовые показатели

**Files:** `src/znop_priority/district.py`, `src/znop_priority/indicators.py`, `config/indicators.json`, `run_pipeline.py`, `data/processed/final_indicators.csv`.

**Interfaces:** `f_score(row)`, `v_from_f(F)`, `k1_from_area(area)`, `g_from_values(green_area_m2, population)`, `p_index(V,G,K1,K2,alpha=0.8)`, `run_indicators(config,root)`.

- [ ] RED: добавить тесты известных F/V, медианы F=5, K1 на границах, G при 12 и 0, P на ручном примере, двух перекрывающихся полигонов и новых статусов ОКН.
- [ ] Запустить self-check и убедиться в ожидаемом FAIL.
- [ ] Реализовать функции, обновить статусы РГИС и `run_indicators`; добавить CLI `indicators`.
- [ ] GREEN: `.venv/bin/python run_pipeline.py indicators && .venv/bin/python run_pipeline.py self-check`; ожидаются 18 строк, 5 synthetic, 13 observed и 17 уникальных ID.

### Task 2: Чувствительность

**Files:** `src/znop_priority/sensitivity.py`, `run_pipeline.py`, `data/processed/sensitivity_values.csv`, `outputs/sensitivity_summary.csv`.

**Interfaces:** `run_sensitivity(config,root)`; 29 альтернативных сценариев по 18 строк.

- [ ] RED: проверить 21 вариант alpha, 2 варианта K1, 5 вариантов K2 и 1 вариант населения; Spearman/Kendall, top-3/top-5 и исходные ID.
- [ ] Запустить self-check и убедиться в FAIL отсутствующего модуля/файлов.
- [ ] Реализовать сценарии и CLI `sensitivity`, не меняя базовый CSV.
- [ ] GREEN: команда `sensitivity && self-check`; 522 строки значений и 29 строк сводки.

### Task 3: Таблицы, карта и полевой список

**Files:** `src/znop_priority/exports.py`, `run_pipeline.py`, `outputs/final_ranking.csv`, `outputs/final_ranking.xlsx`, `outputs/final_ranking.geojson`, `outputs/final_map.png`, `outputs/field_survey_checklist.csv`, `outputs/field_survey_checklist.md`, `notebooks/final_analysis.ipynb`.

**Interfaces:** `run_exports(config,root)` и CLI `exports`.

- [ ] RED: проверить пять объектов полевого списка с названиями, ориентирами и координатами; 17 GeoJSON-полигонов при 18 табличных строках; формулы XLSX; существование PNG и notebook.
- [ ] Запустить self-check и убедиться в FAIL.
- [ ] Реализовать экспорт; на карте один полигон 3076 по max P с явной подписью, synthetic — штриховкой; добавить масштаб, север, источники и белую легенду.
- [ ] Пересчитать XLSX через `recalc.py`, проверить формулы против CSV, открыть PNG и проверить оформление.
- [ ] GREEN: `exports && self-check`, zero formula errors, все пять полевых записей.

### Task 4: Методика, приемка и публикация

**Files:** `README.md`, `AGENTS.md`, `data/data_dictionary.csv`, `data/sources.csv`, `outputs/final_methodology.md`, `outputs/final_validation.md`.

- [ ] Обновить формулы, ограничения, команды, описание synthetic и ссылку на полевой список.
- [ ] Выполнить полный self-check, компиляцию, `git diff --check`, независимый review и исправить Critical/Important.
- [ ] Проверить `git status`, исключить raw/secrets, создать ветку `stage-3-final-indicators` и итоговый коммит по разрешению пользователя.
- [ ] Создать приватный `mfthesun/znop-priority-vyborgsky` через gh при отсутствии, отправить base и feature-ветки, создать PR и сообщить URL.
