# LifeMap AI

Карта доступна по адресу [http://127.0.0.1:8015](http://127.0.0.1:8015/).

Для [запуска с AI](docs/AI.md) после согласования региона и расходов создавайте контейнер карты командой ниже вместо обычного запуска без AI. Если имя уже занято, сначала остановите и переименуйте прежний контейнер. После изменения `.env` контейнер нужно создать заново. Перезапуск сохраняет старые переменные.

```powershell
docker compose -f compose.yaml -f compose.ai.yaml run -d --no-deps --name lifemap-walk -p 127.0.0.1:8015:8000 python python -m uvicorn pipelines.api:app --host 0.0.0.0 --port 8000
```

[Статус ассистента](http://127.0.0.1:8015/api/ai/status) должен показывать `enabled: true`. Проверка статуса не расходует токены.

Запустите Docker Desktop и откройте PowerShell в корне проекта. Основной интерфейс и [диагностическая карта](http://127.0.0.1:8015/#diagnostics) работают в одном контейнере.

При обновлении готовой карты Stage 1 или Stage 2 выполните один раз следующие команды. Импорт данных и пересчёт маршрутов не требуются.

```powershell
docker compose up -d --wait --no-recreate db
npm.cmd ci --prefix frontend
npm.cmd run build --prefix frontend
docker restart lifemap-walk
```

## Обновление геоданных с Stage 3

Для базы с готовыми маршрутами выполните один раз команды ниже по порядку, затем перезапустите контейнер карты. Сохраните локальный PBF. Повторный импорт OSM не нужен.

```powershell
docker compose run --rm --no-deps -T -e OSMIUM_POOL_THREADS=2 python python -m pipelines.extend_pilot
docker compose run --rm --no-deps -T python python -m pipelines.access
docker compose run --rm --no-deps -T python python -m pipelines.completeness
```

## Повторный запуск

Если контейнер `lifemap-walk` уже создан, выполните только эти команды.

```powershell
docker compose up -d --wait --no-recreate db
docker start lifemap-walk
```

## Первый запуск

Понадобятся Docker Compose с Linux-контейнерами amd64, Node.js и npm.

1. Создайте `.env` по образцу [.env.example](.env.example) и задайте уникальный `POSTGRES_PASSWORD`. Если файл уже есть, сохраните его.
2. Соберите образ и запустите базу данных.

```powershell
docker compose build python
docker compose up -d --wait --no-recreate db
```

3. Загрузите и обработайте геоданные (около 845 МБ). Выполняйте команды по очереди. Повторный импорт заменяет содержимое таблиц `pilot_zone` и `pilot_object`.

```powershell
docker compose run --rm --no-deps -T python python -m pipelines.download --download geofabrik_osm
docker compose run --rm --no-deps -T python python -m pipelines.download --download worldcover
docker compose run --rm --no-deps -T -e OSMIUM_POOL_THREADS=2 python python -m pipelines.extract
docker compose run --rm --no-deps -T python python -m pipelines.import_osm
docker compose run --rm --no-deps -T -e OSMIUM_POOL_THREADS=2 python python -m pipelines.extend_pilot
docker compose run --rm --no-deps -T python python -m pipelines.cover
```

4. Рассчитайте граф, сетку и доступность по очереди. Если данные Stage 0.4 уже импортированы, после шага 2 переходите сразу сюда. При обновлении старого расчёта v2 до v3 один раз добавьте `--refresh` к команде `pipelines.grid` после сохранения снимка БД. Для готовой карты v3 используйте «Повторный запуск».

```powershell
docker compose run --rm --no-deps -T python python -m pipelines.walk_source
docker compose run --rm --no-deps -T python python -m pipelines.network
docker compose run --rm --no-deps -T python python -m pipelines.grid
docker compose run --rm --no-deps -T python python -m pipelines.access
docker compose run --rm --no-deps -T python python -m pipelines.completeness
```

5. Соберите интерфейс и запустите карту. Если контейнер `lifemap-walk` уже создан, вместо последней команды выполните `docker restart lifemap-walk`.

```powershell
npm.cmd ci --prefix frontend
npm.cmd run build --prefix frontend
docker compose run -d --name lifemap-walk --no-deps -p 127.0.0.1:8015:8000 python python -m uvicorn pipelines.api:app --host 0.0.0.0 --port 8000
```

## Остановка

```powershell
docker stop lifemap-walk
docker compose stop db
```
