# LifeMap AI

Карта доступна по адресу [http://127.0.0.1:8014](http://127.0.0.1:8014/).

Запустите Docker Desktop и откройте PowerShell в корне проекта.

## Повторный запуск

Если контейнер `lifemap-map` уже создан, выполните только эти команды.

```powershell
docker compose up -d --wait --no-recreate db
docker start lifemap-map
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
docker compose run --rm --no-deps -T python python -m pipelines.cover
```

4. Соберите интерфейс и запустите карту.

```powershell
npm.cmd ci --prefix frontend
npm.cmd run build --prefix frontend
docker compose run -d --name lifemap-map --no-deps -p 127.0.0.1:8014:8000 python python -m uvicorn pipelines.api:app --host 0.0.0.0 --port 8000
```

## Остановка

```powershell
docker stop lifemap-map
docker compose stop db
```
