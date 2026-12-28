# Fix ledger

Проверять каждую следующую версию против этого списка перед сдачей.

- Загрузчики ставятся без системной Java: установщику загрузчика передаётся
  Java из Mojang runtime, скачанная вместе с игрой (`core.bundled_java`).
  Регрессия v3 от Claude: вызов без `java=` — возвращено.
- Автозаход на сервер: Minecraft 1.20+ только quickPlay, старые версии
  `--server/--port`. Регрессия v3: ставилось всё сразу — возвращено ветвление.
- Пресет «Оптимизация» реально ставится: моды проверяются по Modrinth API,
  недоступные попадают в отчёт, остальные ставятся.
- smoke_test падал с KeyError 'optimization': пресеты v3 переименованы
  (id `02-optimization`, поле `loaders`), тест обновлён под v3 и расширен.
- Битые слаги пресетов: entity-texture-features → entitytexturefeatures,
  repurposed-structures → repurposed-structures-forge/-fabric,
  the-twilight-forest → the-twilight-forest-unofficial,
  biomesoplenty → biomes-o-plenty. verify_presets.py: битых слагов 0.
- Выбор версии пресета смотрел только 14 новейших релизов: большие сборки
  не собирались нигде. Теперь 48 релизов, выбирается версия с полным покрытием.
- Каталог падал на «Сборки → Приключение» и быстрых переключениях:
  sanitize_hits + stress_catalog.py зелёный.
- Старые instance.json открываются: неизвестные поля игнорируются, новые
  поля (pinned, launches, created) со значениями по умолчанию.
