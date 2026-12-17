# Приоритизация благоустройства ЗНОП Выборгского района

Воспроизводимая программная часть НИР-3: реестр ЗНОП, `V`, `G`, `K1`, `K2`, `P`, два рейтинга, чувствительность, XLSX, GeoJSON/GeoPackage и карта. Пилот — Шувалово-Озерки, Светлановское и Сампсониевское.

Итог содержит **16 физических объектов и 17 сценарных строк**: для ЗНОП 3076 сохранены записи `3076-N` и `3076-S` с одним родительским полигоном. Четыре объекта без натурных обследований имеют явно маркированный синтетический сценарий. ЗНОП 3214 исключен из пилота как часть единого Удельного парка, которую некорректно анализировать отдельно от целого преимущественно в Приморском районе.

## Модель

`P = (0,80 × V + 0,20 × G) × K1 × K2`.

- `F` — сумма пяти натурных критериев от 0 до 9; `Fнорм=F/9`; `V=4×Fнорм×(1−Fнорм)`.
- `G`: 500-метровый буфер; `Sзел=0,75×` площадь union ЗНОП без двойного счета; `O=Sзел/N`; `G=1` при `O<12` м²/чел, иначе `G=0,5`.
- `K1` — шкала площади НИР-3 по закону № 430-85.
- `K2` — GTFS с пешеходными участками; утвержденные опорные точки `(0;1,00)`, `(15;0,90)`, `(60;0,75)`, `(90;0,60)`, далее плато.
- `rank_all` включает синтетические строки, `rank_observed` — только 13 натурных сценариев.

Для `3022`, `3023`, `3092`, `36-13-8`: `synthetic_flag=true`, `F=5` — медиана 13 натурных сценариев, `V=80/81`. Это **не фактические обследования**. Адреса и координаты для будущей проверки — `outputs/field_survey_checklist.md` и `.csv`.

## Входные данные

Локальные пути задаются в `config/base.json`: DOCX НИР-3, ZIP с 300 паспортами, RAR MapInfo, закон № 430-85, GTFS и Geofabrik OSM. Росстат — `config/population_mo.csv`. Исходники и скриншоты находятся в `data/raw`, которая исключена из git; SHA-256 исходных архивов — `data/manifest.csv`.

Все натурные обследования относятся к сентябрю 2026 г. (`2026-09`, точность — месяц). Точные дни не присваиваются.

## Требования

- Python 3.14 или совместимый Python 3;
- `unrar`, GDAL/OGR;
- зависимости из `requirements.txt`.

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Воспроизведение финальных результатов

Из корня репозитория:

```bash
.venv/bin/python run_pipeline.py indicators
.venv/bin/python run_pipeline.py sensitivity
.venv/bin/python run_pipeline.py exports
.venv/bin/python run_pipeline.py cache-xlsx
.venv/bin/python run_pipeline.py ndvi
.venv/bin/python run_pipeline.py self-check
```

Предварительные этапы при наличии raw:

```bash
.venv/bin/python run_pipeline.py stage1
.venv/bin/python run_pipeline.py district
.venv/bin/python run_pipeline.py population
.venv/bin/python run_pipeline.py accessibility
.venv/bin/python run_pipeline.py k2
```

`notebooks/final_analysis.ipynb` содержит ту же последовательность для Jupyter/Colab. Репозиторий приватный: для Colab требуется доступ к нему и локальные raw только при перестроении исходных входов.

LibreOffice в текущей среде отсутствует. `cache-xlsx` сохраняет формулы и записывает вычисленные Python кэшированные значения; Excel/OnlyOffice может пересчитать формулы при открытии. Проверка `recalc.py` не выполнялась.

## Основные результаты

- `data/processed/final_indicators.csv` — все показатели и ранги;
- `data/processed/sensitivity_values.csv` — 493 значения;
- `outputs/sensitivity_summary.csv` — 29 сценариев, Spearman/Kendall и top-3/top-5;
- `outputs/final_ranking.csv` и `.xlsx` — итоговая таблица;
- `outputs/final_ranking.gpkg` и `.geojson` — 16 полигонов; для 3076 объединены ID сценариев и взято max P;
- `outputs/final_map.png` — карта-схема с OSM-подложкой, масштабом, севером и маркировкой synthetic;
- `outputs/field_survey_checklist.md` и `.csv` — четыре объекта для будущего обследования;
- `outputs/final_methodology.md` — формулы, источники и ограничения;
- `outputs/final_validation.md` — приемка и непроверенные пункты;
- `outputs/ndvi_by_znop.csv`, `.geojson`, `.gpkg` — NDVI 07.09.2026 для 16 ЗНОП;
- `outputs/ndvi_vyborgsky.tif` — NDVI Sentinel-2 L2A, EPSG:32636, 10 м;
- `outputs/ndvi_map.png` — карта среднего NDVI;
- `outputs/ndvi_method.md` и `outputs/ndvi_research.md` — методика и первоисточники;
- `data/processed/registry_all.csv` — 584 районных объекта;
- `data/processed/registry_candidates.csv` — 16 кандидатов;
- `outputs/excluded.csv` — 123 исключения пилотного контура;
- `data/data_dictionary.csv`, `data/sources.csv` — поля и происхождение данных.

## Проверка ОКН и CRS

Площади 13 контрольных объектов совпадают с приложением 1 закона № 430-85 (ред. 29.06.2026). ЗНОП 3093 исключается по подтвержденному ОКН, 3267 включается. Для 3092 и 36-13-8 выполнена пространственная проверка `ZORI_421/ZORI_704`: 60 и 61 внутренняя точка без совпадений; положительный контроль 3093 обнаружен. Доказательства — `config/okn_spatial_checks.csv`.

Исходная CRS MapInfo — `Nonearth`; производные слои используют РГИС `realSrid=99781`. Независимый контроль CRS выполнен по трем объектам OSM и не распространяется на остальные.

## Ограничения

Население распределяется по зданиям только внутри трех МО и не является официальной поадресной численностью. Зеленый контекст ограничен Выборгским районом. У 14 буферов есть здания вне трех МО, а максимальная доля буфера вне района — 37,5%; поля ограничений находятся в итоговой таблице. GTFS содержит ошибку `start_date > end_date` во всех строках `calendar.txt`; применен задокументированный фильтр. NDVI рассчитан по Sentinel-2 L2A за 07.09.2026 как вспомогательный показатель; он не меняет границы, натурные баллы или P.
