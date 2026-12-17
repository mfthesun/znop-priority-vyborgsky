# Воспроизводимый NDVI по Sentinel-2 для ЗНОП Санкт-Петербурга (сентябрь 2026)

Исследование выполнено 2026-12-13. Цель — проверить технические утверждения учебного материала
<https://baltti.github.io/spatial-analysis/> (раздел «Расчёт вегетационных индексов», исходник
[04-vegetation-indices.qmd](https://raw.githubusercontent.com/baltti/spatial-analysis/main/04-vegetation-indices.qmd))
по первоисточникам (ESA/Copernicus, Microsoft Planetary Computer STAC, спецификация L2A/SCL) и
сформулировать рекомендации для реализации поверх `requests`/`rasterio` без новых зависимостей.
Код проекта не менялся, пакеты не устанавливались, полные сцены не скачивались (проверки — только
микро-окна 200×200 пикселей через HTTP Range).

## Ключевые выводы

1. **Формула NDVI и выбор каналов подтверждены**: `NDVI = (NIR − RED) / (NIR + RED)`, для
   Sentinel-2 это B08 (NIR, ~842 нм) и B04 (red, ~665 нм), оба нативно 10 м.
2. **Масштабирование критично**: L2A хранит DN, `DN = 10000 × reflectance`; с processing baseline
   04.00 (введён 25.01.2022) в DN добавлен offset **+1000**, поэтому физическая отражательная
   способность: `reflectance = (DN − 1000) / 10000` для baseline ≥ 04.00 (у выбранных сцен 07.09.2026
   baseline 05.12 — offset обязателен). Эмпирически подтверждено на COG Planetary Computer
   (см. раздел «Проверка значений»): без вычитания offset отражение воды получается 0.145
   (физически невозможно), с offset — 0.045 и NDVI воды ≈ −0.26, что совпадает с учебной таблицей.
3. **Использовать L2A, не L1C**: L2A — атмосферно-корректированная отражательная способность (BOA /
   surface reflectance) плюс слой SCL; L1C — только TOA. Для сопоставимых NDVI во времени нужен L2A.
4. **Маска SCL**: 12 классов (0…11); для NDVI парков исключаются облака/тени/снег/дефекты
   (0, 1, 3, 8, 9, 10, 11; класс 7 — low probability/unclassified — решение зафиксировать в
   протоколе). SCL имеет разрешение 20 м → для маскирования 10-метрового NDVI ресэмплинг только
   **nearest neighbour** (категориальные данные).
5. **Анонимный доступ подтверждён**: STAC search/items у Planetary Computer работает без
   аутентификации; сами COG-файлы требуют SAS-токен, который выдаётся анонимным GET на
   `/api/sas/v1/token/sentinel2l2a01/sentinel2-l2` (права `rl`, TTL ~сутки). Без SAS blob отвечает 409.
6. **Для пилотного bbox найдена малоблачная пара на одну дату**: **07.09.2026, S2B,
   тайлы 36VUM и 35VPG, облачность 0,803% и 1,917%**. Она используется в расчете. Более широкий
   поиск по всему СПб также находит сцену 30.09, но она не заменяет выбор по пилотному bbox.
7. **Атрибуция обязательна**: юридический нотис Copernicus требует указывать
   «Copernicus Sentinel data 2026» (немодифицированные данные) или
   «Contains modified Copernicus Sentinel data 2026» (производные, включая NDVI).

## Учебный материал: что в нём есть и чего нет

Страница курса даёт формулу NDVI, интерпретационную таблицу значений (вода ≈ −0.25, густая
растительность ≈ 0.7 и т.п.) и порядок расчёта в QGIS Raster Calculator на примере **Landsat 8**
(каналы 5 и 4). Технических деталей Sentinel-2 в материале нет: ни про масштаб DN ×10000, ни про
radiometric offset baseline ≥ 04.00, ни про SCL, ни про ресэмплинг. Выводы по этим пунктам ниже
опираются только на первоисточники и собственные проверки, а не на курс.

## 1. Формула и каналы B04/B08

- Формула: `NDVI = (B08 − B04) / (B08 + B04)` — соответствует курсу и общепринятому определению
  (USGS: <https://www.usgs.gov/landsat-missions/landsat-normalized-difference-vegetation-index>).
- B04: red, центр 665 нм, разрешение 10 м; B08: NIR, центр 842 нм, разрешение 10 м —
  подтверждено списком `eo:bands` коллекции STAC `sentinel-2-l2a`
  (<https://planetarycomputer.microsoft.com/api/stac/v1/collections/sentinel-2-l2a>) и таблицей
  каналов Copernicus Data Space
  (<https://documentation.dataspace.copernicus.eu/APIs/SentinelHub/Data/S2L2A.html>).
- Оба канала нативно 10 м, поэтому разрешение/ресэмплинг между B04 и B08 **не нужен** (в отличие
  от пар B8A/B11 и т.п. с 20 м).

## 2. Масштабирование DN и radiometric offset

- Отношение DN к отражению: `DN = 10000 × REFLECTANCE` — официальная документация Copernicus
  Data Space (раздел Units, тот же URL выше).
- Спецификация L2A: пиксель BOA квантуется в 16 бит, значение «directly proportional to
  Bottom-Of-Atmosphere reflectance» (L2A Product Definition Document, ESA S2MPC,
  <https://step.esa.int/thirdparties/sen2cor/2.10.0/docs/S2-PDGS-MPC-L2A-PDD-V14.9-v4.9.pdf>).
- С 25.01.2022 (Processing Baseline 04.00) ESA ввела radiometric offset для L1C/L2A; значение
  фиксировано −1000 (кодируется как `BOA_ADD_OFFSET` в метаданных, формула
  `L2A_BOA = (L2A_DN + BOA_ADD_OFFSET) / BOA_QUANTIFICATION_VALUE`):
  - объявление ESA: <https://sentinels.copernicus.eu/-/deployment-of-sentinel-2-processing-baseline-04.00-and-provision-of-new-sample-products>;
  - документация Copernicus Data Space (раздел Harmonize Values): DN baseline ≥ 04.00 несут
    сдвиг +1000 относительно старых продуктов;
  - номер baseline читается из имени продукта (`N0513` → 05.13) и из свойства
    `s2:processing_baseline` в STAC.
- **Проверка значений (выполнена в этом проекте)**: сцена `S2B_MSIL2A_20260927T093029_R136_T36VUM`
  (baseline 05.13), окно 200×200 пикселей, наложение SCL (nearest, 20→10 м):

  | SCL | класс | DN/10000: red / NDVI | (DN−1000)/10000: red / NDVI |
  |-----|-------|----------------------|------------------------------|
  | 6   | вода  | 0.145 / −0.04        | 0.045 / **−0.26**            |
  | 4   | растительность | 0.135 / 0.31 | 0.035 / **0.65**             |
  | 5   | голая почва | 0.158 / 0.10    | 0.058 / 0.25                 |

  Значения со сдвигом совпадают с физически ожидаемыми и с интерпретационной таблицей курса
  (вода ≈ −0.25); без сдвига отражение воды 0.145 невозможно. **COG Planetary Computer хранят
  исходные DN (offset НЕ вычтен)**, поэтому в пайплайне обязательно: `(DN − 1000) / 10000`
  для baseline ≥ 04.00 (для старых сцен до 2022-01-25 — просто `/ 10000`; правило выбирать по
  `s2:processing_baseline` и фиксировать в протоколе).

## 3. L2A vs L1C

- L1C — TOA-отражение (верх атмосферы); L2A — surface reflectance (BOA) после атмосферной
  коррекции Sen2Cor, плюс AOT, WV и карта классификации сцены (SCL) — Copernicus Data Space,
  <https://documentation.dataspace.copernicus.eu/Data/SentinelMissions/Sentinel2.html>.
- L2A позиционируется как ARD-продукт (analysis ready). Для межсезонного и межгодового сравнения
  NDVI городской растительности L2A — единственный корректный выбор; L1C требовал бы собственной
  атмосферной коррекции.
- Planetary Computer хранит именно L2A, сконвертированный в Cloud-Optimized GeoTIFF
  (описание коллекции, URL в разделе 1).

## 4. SCL: классы и маскирование

Классы SCL (uint8, 20 м), по официальной документации Copernicus Data Space:

| DN | Класс | Использовать для NDVI парков |
|----|-------|------------------------------|
| 0  | No data | нет |
| 1  | Saturated / defective | нет |
| 2  | Dark area pixels (тени рельефа/зданий) | нет (осторожно: в городе затенение снижает NDVI) |
| 3  | Cloud shadows | нет |
| 4  | Vegetation | **да** |
| 5  | Bare soils / not vegetated | да (грунт/покрытия; решение зафиксировать) |
| 6  | Water | да (контроль/исключение из статистики парков) |
| 7  | Clouds low probability / unclassified | по решению (в протоколе зафиксировать; консервативно — исключать) |
| 8  | Clouds medium probability | нет |
| 9  | Clouds high probability | нет |
| 10 | Thin cirrus | нет |
| 11 | Snow / ice | нет (для сентября маловероятен) |

Источники: <https://documentation.dataspace.copernicus.eu/APIs/SentinelHub/Data/S2L2A.html>
(Units → SCL codelist), L2A PDD (раздел 2.2.2 Scene Classification image). Тот же набор классов
используется Copernicus при построении L3-мозаик для отбраковки облачных пикселей
(<https://documentation.dataspace.copernicus.eu/Data/SentinelMissions/Sentinel2.html>, алгоритм
квартальных мозаик: invalid = 1, 3, 7, 8, 9, 10) — разумный готовый прецедент для маски.

## 5. Разрешение и ресэмплинг

- B04/B08: 10 м нативно (подтверждено чтением COG: `res=(10.0, 10.0)`, dtype uint16, EPSG:32636
  для тайла 36VUM).
- SCL: 20 м (dtype uint8, `res=(20.0, 20.0)`). Для наложения на 10-метровые каналы —
  только nearest neighbour (категориальный слой; bilinear/cubic недопустимы). Прецедент в
  документации eo-toolbox и практике Sen2Cor-контура; вывод о «категориальности → nearest»
  также следует из природы codelist.
- Альтернатива без ресэмплинга маски: считать NDVI на сетке 20 м (агрегация B04/B08 окном
  2×2 mean) — меньше «смешения» классов на границах, но итоговый растр 20 м.
- Все производные слои проекта должны переводиться в CRS РГИС `realSrid=99781` для наложения
  на реестр (правило проекта); исходная сетка NDVI — UTM 36N (EPSG:32636), перепроецирование
  через `rasterio.warp.reproject` (бilinear для NDVI, nearest для SCL).

## 6. Доступ: анонимный STAC search и скачивание

Проверено из этого репозитория 2026-12-13:

1. **STAC search — анонимно**. GET
   `https://planetarycomputer.microsoft.com/api/stac/v1/collections/sentinel-2-l2a/items?bbox=...&datetime=...&limit=...`
   (эквивалентный POST `/search`). Фильтры: `bbox`, `datetime`, сортировка по `eo:cloud_cover`
   из свойств айтема; также queryables через
   `/collections/sentinel-2-l2a/queryables`.
2. **SAS-токен — анонимно**. GET
   `https://planetarycomputer.microsoft.com/api/sas/v1/token/sentinel2l2a01/sentinel2-l2` →
   `{"token": "st=...&se=...&sp=rl&...", "msft:expiry": ...}`. Права `rl` (read+list), TTL ~сутки
   (проверено: выдан 16:59, истекает 17:44 следующего дня). Blob без токена отвечает **HTTP 409**.
   Токен кешировать на сессию и обновлять при 403.
3. **COG поддерживают Range GET** — читать только окно AOI, полную сцену (~100 МБ на канал)
   скачивать не нужно. В `rasterio` обязательно
   `Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_HTTP_MAX_RETRY=3)` — без этого
   `rasterio.open()` на blob-URL зависает (GDAL пытается листать «каталог»; воспроизведено).
4. Условия Microsoft: <https://planetarycomputer.microsoft.com/terms> — доступ может требовать
   токенов, возможен rate limiting на egress; лицензия данных — по исходным правам
   (в STAC-коллекции `license: proprietary`, правообладатель ESA).

## 7. Доступность сцен за сентябрь 2026 (пилотный bbox ЗНОП)

Для bbox пилотных ЗНОП STAC вернул 36 объектов на 15 дат. Наиболее подходящая пара:

| Дата | Спутник | Тайл | Облачность, % | Использование |
|------|---------|------|---------------|---------------|
| 2026-09-07 | S2B | **36VUM** | **0,803** | основная мозаика |
| 2026-09-07 | S2B | **35VPG** | **1,917** | основная мозаика |
| 2026-09-14 | S2A/S2B | 36VUM | 9,03–9,74 | запасная |
| 2026-09-14 | S2A/S2B | 35VPG | 4,35–5,24 | запасная |
| 2026-09-22 | S2C | 36VUM/35VPG | 37,6 | резерв с обязательной SCL-маской |

Вывод: для пилота выбрана мозаика 07.09 с очень низкой сценовой облачностью. Облачность задана по
всему тайлу (~110×110 км), поэтому фактическое покрытие проверяется отдельно по каждому ЗНОП через
SCL и `valid_fraction`. Более широкий поиск по всему СПб может возвращать другие оптимальные даты;
это не меняет выбор для данного bbox.

## 8. Требования атрибуции

- Юридический нотис Еврокомиссии по данным Copernicus Sentinel
  (<https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice>):
  свободный доступ; при публичном распространении указывать источник —
  «Copernicus Sentinel data [Year]»; для адаптированных/модифицированных данных —
  «Contains modified Copernicus Sentinel data [Year]». NDVI-растр и производные карты — это
  modified data → обязательна вторая формулировка с годом съёмки (2026) в методологии,
  на картах и в метаданных выходных файлов.
- Дополнительно корректно упомянуть Microsoft Planetary Computer как канал доступа
  («accessed via Microsoft Planetary Computer, STAC API») — требование практики, не прямое
  условие лицензии Copernicus.

## 9. Рекомендации по реализации (requests + rasterio + numpy, без новых зависимостей)

1. **Поиск сцены**: `requests.get` к items/search с `bbox` ЗНОП (буфер ~5 км), `datetime=2026-09-01/2026-10-01`,
   сортировка по `eo:cloud_cover`; отобрать 1–3 сцены, записать `id`, `s2:processing_baseline`,
   `eo:cloud_cover` в протокол (CSV/JSON) для воспроизводимости.
2. **Токен**: один GET к SAS-endpoint, добавить `?{token}` к href активов B04/B08/SCL; кешировать
   в памяти на прогон; при 403 — перезапросить.
3. **Чтение**: `rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_HTTP_MAX_RETRY=3)`;
   пересчёт bbox AOI в EPSG:32636 (`pyproj` уже доступен как зависимость rasterio либо через
   `rasterio.warp.transform_bounds` — без новых импортов) и чтение только `Window` AOI.
4. **Калибровка**: `offset = 1000 if float(baseline) >= 4.0 else 0`;
   `red = (b04.astype('float32') - offset) / 10000`, аналогично nir. Всю арифметику — во
   float32 (uint16-переполнение недопустимо). DN ≤ 0 трактовать как no-data (в тегах COG
   nodata не задан — `src.nodata is None`, проверено; флаг `s2:nodata_pixel_percentage` в айтеме).
5. **Маска**: SCL read (20 м) → `reproject(..., Resampling.nearest)` на сетку 10 м; допустимые
   классы {4, 5, 6} (+7 — только при явном решении в протоколе); итог `ndvi = where(mask, ndvi, nan)`.
6. **Композит (если сцен > 1)**: поэлементный `nanmedian` по aligned-массивам после общей маски.
7. **Выход**: GeoTIFF float32 (или COG через `rasterio` с tiled-опциями) в EPSG:32636 + копия,
   перепроецированная в локальный CRS проекта (99781) правилом bilinear; в метаданные/сопроводительный
   CSV — id сцен, baseline, offset, список исключённых классов SCL, дата доступа, атрибуция
   «Contains modified Copernicus Sentinel data 2026».
8. **Валидация**: контрольные пороги на тестовом окне — NDVI воды (Нева/залив, SCL=6) в
   диапазоне −0.35…−0.15, NDVI густой растительности > 0.4; если водный NDVI ≈ 0 ± 0.1 —
   почти наверняка забыто вычитание offset 1000.

## Рабочие URL (первоисточники)

- Коллекция STAC: <https://planetarycomputer.microsoft.com/api/stac/v1/collections/sentinel-2-l2a>
- STAC search (POST): <https://planetarycomputer.microsoft.com/api/stac/v1/search>
- SAS-токен: <https://planetarycomputer.microsoft.com/api/sas/v1/token/sentinel2l2a01/sentinel2-l2>
- Условия использования PC: <https://planetarycomputer.microsoft.com/terms>
- Copernicus Data Space — Sentinel-2 (L1C/L2A/L3, SCL-алгоритмы мозаик):
  <https://documentation.dataspace.copernicus.eu/Data/SentinelMissions/Sentinel2.html>
- Copernicus Data Space — S2L2A API (Units, SCL codelist, Harmonize Values):
  <https://documentation.dataspace.copernicus.eu/APIs/SentinelHub/Data/S2L2A.html>
- ESA — внедрение Processing Baseline 04.00 (25.01.2022):
  <https://sentinels.copernicus.eu/-/deployment-of-sentinel-2-processing-baseline-04.00-and-provision-of-new-sample-products>
- ESA S2MPC — L2A Product Definition Document (BOA-квантование, SCL):
  <https://step.esa.int/thirdparties/sen2cor/2.10.0/docs/S2-PDGS-MPC-L2A-PDD-V14.9-v4.9.pdf>
- Юридический нотис Copernicus Sentinel (атрибуция):
  <https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice>
- Учебный материал: <https://baltti.github.io/spatial-analysis/> (NDVI-страница:
  <https://baltti.github.io/spatial-analysis/04-vegetation-indices.html>)
