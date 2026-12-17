# Карта доказательств NDVI

| Критерий спеки | Доказательство |
|---|---|
| Формула, offset, нулевой знаменатель, SCL | `.agent/tasks/ndvi/raw/self_check.log`: блок `PASS: NDVI radiometry, SCL mask...`; `src/znop_priority/ndvi.py` |
| Реальные сцены 07.09.2026 и мозаика | `data/processed/ndvi_scenes.json`; `.agent/tasks/ndvi/raw/run_ndvi.log`: 2 scenes, grid 360×1169 |
| 16 объектов и статистики | `outputs/ndvi_by_znop.csv`; `.agent/tasks/ndvi/raw/outputs_check.log`: 16 objects, 16/16 ok |
| Диапазон и покрытие | `raw/outputs_check.log`: NDVI mean 0,481123839–0,843897871; min valid_fraction 0,665961945 |
| GeoJSON/GPKG/GeoTIFF | `outputs/ndvi_by_znop.geojson`, `.gpkg`, `outputs/ndvi_vyborgsky.tif`; raw outputs check: 400948 valid raster pixels |
| P не изменен | `.agent/tasks/ndvi/raw/p_unaffected.log` пуст при `git diff --exit-code origin/main -- data/processed/final_indicators.csv` |
| Полный self-check и компиляция | `.agent/tasks/ndvi/raw/self_check.log`; `.agent/tasks/ndvi/raw/py_compile.log` |
| Карта и атрибуция | `outputs/ndvi_map.png`, открыта средством Read: шкала, север, 1 км, дата, SCL, Copernicus/PC/OSM |
| Методика и первоисточники | `outputs/ndvi_method.md`, `outputs/ndvi_research.md`, `data/sources.csv` |
| Независимый вердикт | `.agent/tasks/ndvi/verdict.json`, `.agent/tasks/ndvi/problems.md` — заполняет свежий верификатор |
