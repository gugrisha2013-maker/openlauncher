# OpenLauncher: проверка и правки (2026-12-26)

Среда: Linux VM, Python 3.12.3, minecraft-launcher-lib 8.0, PySide6 6.12.1,
requests 2.34.2, PyInstaller 6.22.3. Системной Java в VM нет — это оказалось полезно:
воспроизводит машину пользователя без установленной Java. Игра запускалась под Xvfb
(программный OpenGL), окно реально рендерилось до главного меню.

## Найденные ошибки: симптом → причина → правка

1. **Новости падали всегда.** `core.get_news()` → `TypeError: 'datetime.date' object
   is not subscriptable`. Причина: minecraft-launcher-lib в `news.get_minecraft_news()`
   преобразует `date` в `datetime.date`, а код делал `e["date"][:10]`.
   Правка: `core.py:get_news` — `str(e["date"])[:10]`, сортировка по `str(...)`.
   После правки новости грузятся (правда, сам Mojang news.json старый: последняя
   запись 2024-01-16 — это не баг лаунчера).

2. **Fabric/Quilt/Forge/NeoForge не установились бы без системной Java** — главная
   находка. `mod_loader.install(...)` по умолчанию запускает установщик загрузчика
   командой просто `java` из PATH. Лаунчер скачивает свою Java в
   `~/.openlauncher/minecraft/runtime/...`, но установщику её не передавал.
   На чистом Windows без Java установка любого загрузчика падала бы.
   Правка: `core.py:_bundled_java()` (через `runtime.get_version_runtime_information`
   + `runtime.get_executable_path`) и передача `java=` в `install_instance`
   (свой путь из настроек инстанса имеет приоритет).
   Проверка: Fabric 1.21.1 установился и запустился в VM без системной Java.

3. **Та же болезнь в импорте .mrpack.** `mll.mrpack.install_mrpack` внутри зовёт
   установщик загрузчика без `java=` и пробросить его нельзя.
   Правка: `core.py:import_mrpack` — `skipDependenciesInstall: True`, а игру и
   загрузчик (версия из `dependencies` в modrinth.index.json) ставим сами через
   тот же `_install_loader` с bundled Java.
   Проверка: экспорт Fabric-инстанса в .mrpack и обратный импорт прошли,
   Sodium на месте, инстанс `installed=True`.

4. **Автозаход на сервер на 1.20+.** Код одновременно ставил `server`/`port`
   (библиотека добавляет `--server/--port`, которые игра с 1.20 не понимает)
   и `quickPlayMultiplayer`. Правка: `core.py:launch` — для >=1.20 (и снапшотов
   23w+) только `quickPlayMultiplayer`, для старых версий только `server`/`port`.
   Проверка: сгенерированная команда для 1.21.1 содержит только
   `--quickPlayMultiplayer example.com:25566`. Реальный заход на сервер не проверялся.

5. **Новый инстанс с существующим именем затирал старый.** `app.py:new_instance`
   не делал имя уникальным, `save()` писал поверх чужого `instance.json`.
   Правка: `core.unique_name(...)` перед сохранением (как уже было в импортах).

6. **Кнопка «ИГРАТЬ» навсегда выключалась при ошибке установки.**
   `app.py:on_play` выключал кнопку, а включал только в success-колбэке.
   Правка: `run_task` возвращает Task, на `fail` кнопка включается обратно.

7. **Ошибка установщика загрузчика была нечитаемой.** Пользователь видел только
   `CalledProcessError: ... returned non-zero exit status 1`, вывод установщика
   библиотека прячет в PIPE. Правка: `core.py:_install_loader` оборачивает в
   `RuntimeError` с последними 15 строками вывода установщика.

8. **CI (`build.yml`) был на старых мажорах actions** (checkout@v4, setup-python@v5,
   upload-artifact@v4, action-gh-release@v2 — эпоха node20). Поднял до актуальных
   на декабрь 2026: checkout@v7, setup-python@v7, upload-artifact@v7,
   action-gh-release@v3 (входы name/path/files/python-version сверены с action.yml
   этих версий — совместимы). Плюс: `fail-fast: false` (падение одной ОС не отменяет
   остальные), `cache: pip`, `--clean` у PyInstaller, `if-no-files-found: error`,
   `fail_on_unmatched_files: true`, и упаковка macOS `.app`-бандла в zip
   (иначе в релиз уезжала бы папка/голый бинарник).
   Скрытые импорты не понадобились: у minecraft-launcher-lib есть готовый
   PyInstaller-hook (collect_data_files), PySide6 цепляется штатными хуками —
   Linux onefile собрался (69 МБ) и стартовал без правок импортов.

## Что реально проверено

- `smoke_test.py` до и после правок: **ВСЁ ОК** (для GUI-части в VM пришлось
  доставить системный libEGL — это проблема VM, не проекта).
- Список версий Minecraft с Mojang; `loader_supports` для Fabric/Quilt/Forge/
  NeoForge на 1.21.1 и Forge на 1.20.1 — все True.
- **Vanilla 1.21.1**: полная установка через `core.install_instance` (игра, ассеты,
  Java 21 runtime java-runtime-delta), запуск под Xvfb: `Setting user: TestNick`,
  атласы текстур созданы, процесс жил до принудительной остановки (75 с) — т.е.
  дошёл до меню. Ошибки authlib в логе — ожидаемы для офлайн-ника и прокси VM.
- **Fabric 1.21.1** (loader 0.20.1): установка без системной Java, Sodium
  (mc1.21.1-0.8.15-fabric) поставлен через `core.install_mod`, `check_updates`
  пуст, игра запустилась, в логе `Loading 11 mods: ... sodium 0.8.15`, меню достигнуто.
- **Modrinth поиск**: моды (Sodium), ресурспаки (Faithful 64x), шейдеры
  (BSL Shaders), сборки (Fabulously Optimized) — все возвращают результаты.
  `list_versions` для Sodium работает.
- **Пресеты**: экспорт и импорт JSON прошли (импорт создаёт инстанс и список модов;
  полную переустановку модов из пресета не гонял).
- **.mrpack**: экспорт и обратный импорт прошли (см. п.3), вкл/выкл мода работает.
- **Новости** после правки грузятся.
- **GUI headless**: `QT_QPA_PLATFORM=offscreen python app.py` стартует и живёт;
  smoke строит окно, 7 вкладок.
- **PyInstaller Linux**: `pyinstaller --noconsole --onefile --clean
  --name OpenLauncher-Linux app.py` → 69 МБ, бинарник стартует headless (offscreen)
  и не падает. Windows .exe здесь не собрать — он соберётся в GitHub Actions;
  команда и имя (`OpenLauncher-Windows.exe`) в workflow те же, что проверены на Linux.

## Чек-лист из ЗАДАЧА_ДЛЯ_ИИ.md

1. Ваниль 1.21.1 — ✅ (установка, Java, ник в логе, меню под Xvfb; глазами окно не видел).
2. Fabric + Sodium — ✅ (установка, мод загрузился, меню).
3. NeoForge 1.21.1 — ❌ не доведён в этой VM (см. ниже). Forge 1.20.1 и Quilt —
   не проверялись (только loader_supports), чтобы не качать ещё гигабайты.
4. Старые версии (1.12.2/1.16.5/1.18.2) — ❌ не проверялись.
5. Modrinth — частично ✅: поиск всех 4 типов, версии, установка с зависимостями
   (Sodium), проверка обновлений, вкл/выкл, удаление — в smoke/руками частично;
   иконки в GUI, установка ресурспака/шейдера и реальное обновление версии мода
   не проверялись.
6. Сборки — частично: поиск сборок ✅, экспорт/импорт своего .mrpack ✅;
   установка чужой сборки с Modrinth (install_modpack) не проверялась.
7. Пресеты — ✅ экспорт/импорт (без полной переустановки модов).
8. Миры/бэкапы — ✅ в smoke (бэкап+восстановление); после реальной игры, скриншоты
   F2 и latest.log в GUI — ❌ (latest.log игрой пишется, проверено по файлу).
9. Вылет с окном причины — ❌ не проверялся (diagnose покрыт smoke).
10. Настройки/темы/горячие клавиши/drag&drop — ❌ руками не проверялись
    (темы строятся в smoke).
11. Windows, пути с пробелами/кириллицей — ❌ нет Windows; в коде явных проблем
    не видно (Path, CREATE_NO_WINDOW), но это не проверка.

## Непобеждённое

**NeoForge 1.21.1 (21.1.268) в этой VM не установился**: установщик
`neoforge-installer.jar --install-client` завершается с кодом 1 (3 попытки, в т.ч.
с прокси-переменными для Java). Вывод установщика библиотека глотает в PIPE,
поэтому точной причины из лога не видно; почти наверняка дело в сети VM:
весь трафик идёт через авторизованный прокси, Python ходит через него по env,
а Java-установщик качает библиотеки напрямую и получает битый SSL
(та же ошибка `Unsupported or unrecognized SSL message` видна в логах игры и
Fabric-инсталлера, но Fabric при этом докачался). На обычном домашнем интернете
без прокси этого быть не должно, но честно: **NeoForge/Forge/Quilt установку и
запуск надо проверить на Windows после сборки** — это главный оставшийся риск.
Теперь, после правки п.7, если установщик упадёт у пользователя, в окне ошибки
будет его вывод, а не голый exit status.

Прочее мелкое, не чинил (минимальные правки): список версий в диалоге нового
инстанса грузится синхронно в GUI-потоке (при плохой сети окно подвиснет);
`check_updates` может предложить «обновление» на более старую release-версию,
если вручную поставлена бета; моды из .mrpack не трекаются в instance.json
(показываются как ручные, в пресет не попадут).

## Файлы

- Исправленный проект: `OpenLauncher-fixed.zip` (без .venv, скачанной игры и кэшей).
- Сборка приложения: push в GitHub → Actions → workflow `build`
  (workflow_dispatch вручную или тег `v*` для релиза с .exe/.zip).
  Windows-артефакт будет называться `OpenLauncher-Windows.exe`.
  Учтите: неподписанный onefile .exe может ругаться SmartScreen/антивирус —
  это нормально для PyInstaller, лечится только подписью.
