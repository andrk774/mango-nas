# Что пригодилось из готовых проектов

Изучил публичные репозитории, README и сведения о лицензиях на GitHub. Для TrueNAS дополнительно сверил схемы методов и версии протокола. Чужие ОС и серверы в рамках этого сравнения не разворачивались. Оценка касается архитектуры и применимости к небольшой установке.

| Проект и источник | Лицензия проекта | Что даёт и какое решение принято |
|---|---|---|
| [TrueNAS Middleware](https://github.com/truenas/middleware) | LGPL-3.0 | Операции с пулами, сервисами и приложениями остаются на стороне TrueNAS. Mango запрашивает только нужные поля через API. |
| [TrueNAS WebUI](https://github.com/truenas/webui) | GPL-3.0 | Полноценное администрирование NAS. В Mango свой компактный интерфейс. Создание пула, замена накопителя и настройка ACL выполняются в официальной панели. |
| [TrueNAS API Client](https://github.com/truenas/api_client#version-compatibility--features) | LGPL-3.0 | Матрица версий показывает различия между устаревшим WebSocket и JSON-RPC 2.0. Целевой вариант Mango — 25.10, WSS, проверка сертификата и отдельный ключ. |
| [OpenMediaVault](https://github.com/openmediavault/openmediavault/blob/master/COPYING) | GPL-3 по умолчанию, есть исключения | NAS на Debian с модульной архитектурой и SMB/CIFS. Подходит как готовый сервер для Samba, если нужны доменные пользователи и сетевые диски Windows. Учётные записи Mango действуют только в Mango. |
| [CasaOS](https://github.com/IceWhaleTech/CasaOS) | Apache-2.0 | Простая панель и приложения для домашнего сервера. В Mango доступ к функциям через карточки, запуск через Compose, управление приложениями по списку на TrueNAS. |
| [copyparty](https://github.com/9001/copyparty#accounts-and-volumes) | MIT | Полезная модель отдельных томов и прав пользователя на каждый том. Mango хранит свои права в SQLite и проверяет их для HTTP и WebDAV. Докачка и FTP в эту версию не входят. |
| [WsgiDAV](https://github.com/mar10/wsgidav) | MIT | Эталон для сравнения возможностей WebDAV, включая провайдеров и блокировки. Mango поддерживает ограниченный набор методов без блокировок и замены существующих файлов. |
| [File Browser](https://github.com/filebrowser/filebrowser) | Apache-2.0 | Наглядный пример интерфейса для работы с выделенной директорией. На момент проверки репозиторий помечен как архивный. В зависимостях отсутствует. |
| [restic](https://github.com/restic/restic) | BSD-2-Clause | Инструмент для резервного копирования, дедупликации, шифрования, проверки и восстановления. Для независимой копии за пределами NAS стоит применять отдельно. Mango выпускает переносимые полные ZIP без шифрования. |
| [OpenZFS](https://github.com/openzfs/zfs/blob/master/LICENSE) | CDDL-1.0 по умолчанию, есть исключения | Целостность блоков, снимки, scrub и восстановление из избыточности относятся к слою файловой системы. В Mango есть команда создания снимка выбранного датасета TrueNAS. |
| [Scrutiny](https://github.com/AnalogJ/scrutiny) | MIT | Сбор S.M.A.R.T. и история показателей накопителей. В Mango есть локальный просмотр выгрузки smartctl. Контейнер обходится без доступа к /dev и привилегированного режима. |
| [Healthchecks](https://github.com/healthchecks/healthchecks) | BSD-3-Clause | Контроль пропущенных заданий. Mango хранит очередь, результаты и факт прерывания. Независимая сигнализация об остановке хоста требует отдельного сервиса. |

## Проверенные интерфейсы TrueNAS

- [Каталог API 25.10](https://api.truenas.com/v25.10/), [авторизация](https://api.truenas.com/v25.10/api_methods_auth.login_with_api_key.html) и [схема авторизации](https://github.com/truenas/middleware/blob/master/src/middlewared/middlewared/api/v25_10_0/auth.py).
- [Пулы](https://github.com/truenas/middleware/blob/master/src/middlewared/middlewared/api/v25_10_0/pool.py), [диски](https://github.com/truenas/middleware/blob/master/src/middlewared/middlewared/api/v25_10_0/disk.py), [расписание scrub](https://github.com/truenas/middleware/blob/master/src/middlewared/middlewared/api/v25_10_0/pool_scrub.py) и [SMB](https://api.truenas.com/v25.10/api_methods_sharing.smb.query.html).
- [Приложения](https://github.com/truenas/middleware/blob/master/src/middlewared/middlewared/api/v25_10_0/app.py) и [снимки](https://github.com/truenas/middleware/blob/master/src/middlewared/middlewared/api/v25_10_0/pool_snapshot.py).

## Практический выбор

Для небольшого сервера Linux можно начинать с контейнера Mango NAS и выделенного каталога. Для нескольких физических дисков и восстановления после отказа сначала настройте ZFS, зеркала или RAIDZ и независимый бэкап. Затем подключите Mango к выделенным каталогам. Подключение WSS отвечает за мониторинг и команды. Доступ к самим файлам предоставляет подключённый том.

Реализация Mango самостоятельная. Исходники перечисленных проектов в дистрибутив не включены. Лицензии используемых значков Lucide и шрифтов Manrope находятся в каталоге licenses. Перед распространением сторонних программ уточняйте условия конкретной версии и входящих в неё компонентов.
