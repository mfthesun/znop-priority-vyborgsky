# Замороженная спека NDVI

Дата: 2026-12-13.

Цель: реальный воспроизводимый NDVI Sentinel-2 L2A для 16 пилотных ЗНОП за 07.09.2026, опубликованный в GitHub через PR. Полный расчетный контракт: `changes/ndvi-sentinel2/specs/ndvi.md`.

Обязательные критерии:
1. `NDVI=(NIR-RED)/(NIR+RED)` после `DN×0,0001−0,1`; аналитический пример 0,6/0,8 = 1/7; нулевой знаменатель/nodata без результата.
2. Мозаика 36VUM+35VPG, EPSG:32636, 10 м; SCL nearest; остаются только SCL 4 и 5.
3. 16 строк и 16 геометрий; mean/median/std/p10/p90, valid_pixels/polygon_pixels/valid_fraction, scene/date/cloud/mask; недостаточное покрытие маркируется.
4. CSV, GeoJSON, GPKG, GeoTIFF, PNG, методика и источники существуют и читаются.
5. NDVI не меняет P, исходные границы или натурные баллы.
6. `.venv/bin/python run_pipeline.py self-check` и `.venv/bin/python -m py_compile run_pipeline.py src/znop_priority/*.py` проходят.
7. PNG визуально проверен; независимый верификатор дает pass или перечень несоответствий.

Не входит: интеграция NDVI в P, временной ряд, наземная валидация NDVI, изменение юридических границ, новая модель приоритетности.

Команды проверки:
```bash
.venv/bin/python run_pipeline.py self-check
.venv/bin/python -m py_compile run_pipeline.py src/znop_priority/*.py
.venv/bin/python - <<'PY'
import pandas as pd, json, rasterio
x=pd.read_csv('outputs/ndvi_by_znop.csv')
assert len(x)==16 and x.znop_id.nunique()==16
assert (x.loc[x.ndvi_status=='ok','ndvi_mean'].between(-1,1)).all()
g=json.load(open('outputs/ndvi_by_znop.geojson'))
assert len(g['features'])==16
with rasterio.open('outputs/ndvi_vyborgsky.tif') as s:
 assert s.crs.to_epsg()==32636 and s.nodata==-9999
print('NDVI outputs PASS')
PY
```
