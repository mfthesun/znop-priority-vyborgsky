# NDVI Sentinel-2 для пилотных ЗНОП

## Цель

Добавить в GitHub воспроизводимый спутниковый блок НИР-3: NDVI за сентябрь 2026 для 16 физических объектов пилота, таблицу статистик, GeoJSON/GeoPackage, растр NDVI и карту.

## Решение

Использовать Sentinel-2 L2A через Microsoft Planetary Computer STAC без новых Python-зависимостей. Для полного покрытия необходима мозаика MGRS-тайлов `36VUM` и `35VPG`. Выбрана дата 07.09.2026: `eo:cloud_cover` равно 0,803372% и 1,919982% соответственно.

NDVI остается вспомогательным показателем. Он не меняет юридические границы, натурные F/V, G/K1/K2, P или рейтинг.

## Выходы

- `config/ndvi.json`;
- `src/znop_priority/ndvi.py` и CLI `ndvi`;
- `outputs/ndvi_by_znop.csv`, `.geojson`, `.gpkg`;
- `outputs/ndvi_vyborgsky.tif`;
- `outputs/ndvi_map.png`;
- `outputs/ndvi_method.md`, `outputs/ndvi_validation.md`;
- исследование источников `outputs/ndvi_research.md`.

## Проверка

Аналитические тесты формулы, радиометрии, SCL и пропусков; реальный расчет по сценам; контроль покрытия каждого объекта; чтение растра/GeoJSON; визуальный контроль PNG; свежий независимый верификатор по `.agent/tasks/ndvi/spec.md`.
