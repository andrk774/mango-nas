# Mango NAS 0.2.1 Preview · интерфейс

[Вернуться к проекту](../README.md) · [Запуск в Docker](../README.md#quick-start)

**На экранах приведены тестовые данные.** Для просмотра в полном размере нажмите на любой снимок.

[![Обзор сервера, папки и использование диска](screenshots/home.png)](screenshots/home.png)

## Файлы и доступ

У администратора и участников разные права на каждую папку. На экране WebDAV показан адрес временной локальной установки.

| Вход на сервер | Общие папки |
|:---:|:---:|
| [![Вход на сервер](screenshots/login.png)](screenshots/login.png) | [![Общие папки](screenshots/files.png)](screenshots/files.png) |

| Файлы и вложенные каталоги | Импорт снимков с телефона |
|:---:|:---:|
| [![Файлы и вложенные каталоги](screenshots/documents.png)](screenshots/documents.png) | [![Импорт снимков с телефона](screenshots/photos.png)](screenshots/photos.png) |

| Настройка прав пользователя | Пути WebDAV и доступ к ним |
|:---:|:---:|
| [![Настройка прав пользователя](screenshots/permissions.png)](screenshots/permissions.png) | [![Пути WebDAV и доступ к ним](screenshots/network.png)](screenshots/network.png) |

## Резервные копии и диски

На стенде одна файловая система. На своём сервере храните копии на отдельном носителе. Предупреждение SMART показано на примере тестового отчёта NVMe.

| Архивы и история восстановления | Квота и ежедневное копирование |
|:---:|:---:|
| [![Архивы и история восстановления](screenshots/backups.png)](screenshots/backups.png) | [![Квота и ежедневное копирование](screenshots/schedule.png)](screenshots/schedule.png) |

| Занятое место и квоты папок | Ошибки носителя в отчёте SMART |
|:---:|:---:|
| [![Занятое место и квоты папок](screenshots/disks.png)](screenshots/disks.png) | [![Ошибки носителя в отчёте SMART](screenshots/smart.png)](screenshots/smart.png) |

## Управление сервером

Планировщики помогают рассчитать ёмкость массива и подготовить сетевую папку. Применение конфигурации на хосте требует отдельного шага.

| Службы и состояние сервера | Расчёт ёмкости RAIDZ2 |
|:---:|:---:|
| [![Службы и состояние сервера](screenshots/system.png)](screenshots/system.png) | [![Расчёт ёмкости RAIDZ2](screenshots/raid.png)](screenshots/raid.png) |

| План сетевой папки | Каталог приложений |
|:---:|:---:|
| [![План сетевой папки](screenshots/share-plan.png)](screenshots/share-plan.png) | [![Каталог приложений](screenshots/store.png)](screenshots/store.png) |

| Карточка IT-Tools | Журнал операций |
|:---:|:---:|
| [![Карточка IT-Tools](screenshots/app.png)](screenshots/app.png) | [![Журнал операций](screenshots/events.png)](screenshots/events.png) |

## На телефоне

Мобильная вёрстка в Chromium при ширине экрана 390 пикселей.

| Обзор | Документы | Загрузка фото |
|:---:|:---:|:---:|
| [![Обзор](screenshots/mobile-home.png)](screenshots/mobile-home.png) | [![Документы](screenshots/mobile-documents.png)](screenshots/mobile-documents.png) | [![Загрузка фото](screenshots/mobile-photos.png)](screenshots/mobile-photos.png) |

| Навигация | Приложения | Копии |
|:---:|:---:|:---:|
| [![Навигация](screenshots/mobile-menu.png)](screenshots/mobile-menu.png) | [![Приложения](screenshots/mobile-store.png)](screenshots/mobile-store.png) | [![Копии](screenshots/mobile-backups.png)](screenshots/mobile-backups.png) |

## Установка с ISO

Слева показан BIOS, справа — UEFI. Обе виртуальные машины QEMU дошли до выбора языка. Полную установку на диск в этом тесте не выполняли. [Руководство по установке](HOST.md)

[![Загрузка установщика Mango NAS в BIOS и UEFI](screenshots/installer.png)](screenshots/installer.png)
