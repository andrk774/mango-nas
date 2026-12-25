"use strict";
const cli = (text) => `<code class="cli">${esc(text)}</code>`;
const callout = (icon, title, description, right = "") =>
  `<section class="callout"><div class="stamp">${ico(icon, 28)}</div><div class="grow"><h2>${esc(title)}</h2><p>${esc(description)}</p></div>${right}</section>`;
const hostStatus = () =>
  info.host.online ? badge("Агент в сети") : badge("Агент отключён", "gray");
const agentNote = () =>
  info.host.online
    ? ""
    : block(
        "Подключение агента",
        only("agent", "Как подключить", "Info"),
        note(
          "Для управления приложениями и проверки дисков подключите локальный агент Debian. В установочном ISO он уже включён.",
        ),
      );
function photos() {
  const list = Object.fromEntries(
    info.shares.filter((s) => s.mode === "rw").map((s) => [s.slug, s.title]),
  );
  return (
    callout(
      "Smartphone",
      "Из галереи в личное облако",
      "Выберите снимки на телефоне. Оригиналы сохранятся без сжатия и изменений.",
    ) +
    `<div class="equal">${block("Импорт фотографий", "", Object.keys(list).length ? `<form id="sync">${choice("Папка назначения", "slug", list, "photos")}<label class="picker">${ico("CloudUpload", 33)}Выберите снимки<input type="file" name="pictures" accept="image/jpeg,image/png,image/gif,image/heic,image/heif,image/avif,image/webp" multiple required></label><progress hidden max="1" value="0"></progress><p aria-live="polite" id="progress"></p>${submit("Синхронизировать")}</form>` : blank("Нужна хотя бы одна папка с правом записи."))}
 ${block(
   "Как это работает",
   "",
   [
     [
       "FolderSync",
       "Копирование в одну сторону",
       "Файлы появятся в подпапке «Фото с телефона». Удаление на телефоне не затрагивает сервер.",
     ],
     [
       "CheckCheck",
       "Без дубликатов",
       "Вместо имени файла используется SHA-256 содержимого. Совпадения проверяются на сервере внутри альбома.",
     ],
     [
       "Smartphone",
       "Держите страницу открытой",
       "За один раз можно выбрать несколько снимков. Для фоновой отправки настройте WebDAV в мобильном клиенте.",
     ],
     [
       "Image",
       "Форматы",
       "JPEG, PNG, GIF, HEIC, WebP и AVIF. До " +
         bytes(info.limit) +
         " на файл.",
     ],
   ]
     .map(
       ([i, t, d]) =>
         `<div class="item">${symbol(i)}<div class="grow"><strong>${t}</strong><small>${esc(d)}</small></div></div>`,
     )
     .join("") + btn("nav", "Открыть WebDAV", "Network", "network"),
 )}</div>`
  );
}
function bindPhotos() {
  form("#sync", async (d, f) => {
    const files = [...f.elements.pictures.files],
      bar = f.querySelector("progress"),
      label = $("#progress");
    let saved = 0,
      duplicates = 0;
    const errors = [];
    bar.max = files.length;
    bar.value = 0;
    bar.hidden = false;
    for (const file of files) {
      if (!f.isConnected) return;
      label.textContent = `Снимок ${bar.value + 1} из ${files.length}`;
      try {
        if (file.size > info.limit) throw Error("Превышен лимит");
        const res = await api("photos/" + d.slug, file, "PUT");
        if (res.duplicate) duplicates++;
        else saved++;
      } catch (error) {
        errors.push(file.name + " — " + error.message);
      }
      bar.value++;
    }
    label.textContent = `Добавлено ${saved} · Уже в альбоме ${duplicates} · Ошибок ${errors.length}`;
    f.querySelector(".error").textContent = errors.slice(0, 4).join(" • ");
    f.querySelector("[data-act=album]")?.remove();
    if (saved + duplicates)
      f.insertAdjacentHTML(
        "beforeend",
        btn("album", "Перейти в альбом", "FolderOpen", d.slug),
      );
  });
}
const appIcons = {
  tools: ["CodeXml", "teal"],
  uptime: ["Activity", "violet"],
  pdf: ["FileText", "rose"],
  metrics: ["Server", "blue"],
  workspace: ["CodeXml", "violet"],
};
const commands = {
  install: "Установить",
  start: "Запустить",
  stop: "Остановить",
};
const states = {
  missing: "Не установлено",
  running: "Работает",
  stopped: "Остановлено",
  conflict: "Имя занято",
  error: "Нет данных",
  queued: "В очереди",
  done: "Готово",
  failed: "Ошибка",
  expired: "Истёк срок",
  unknown: "Проверьте сервер",
};
function store() {
  const { catalog, online, report, commands: history } = info.host;
  const tiles = Object.entries(catalog)
    .map(([k, a]) => {
      const state = online ? report.apps?.[k] : null;
      const action = { missing: "install", running: "stop", stopped: "start" }[
        state
      ];
      const pending = history.find(
        (c) => c.app === k && ["queued", "running"].includes(c.state),
      );
      const label = pending
        ? pending.state === "queued"
          ? "В очереди"
          : "Выполняется"
        : states[state] || "Каталог";
      return `<section class="panel product"><div class="line">${symbol(...appIcons[k])}${badge(label, state === "running" ? "teal" : "gray")}</div><h2>${esc(a.name)}</h2>${note(a.description)}<div class="line">${btn("appDetails", "Описание", "Info", k, "text")}${!pending && action ? btn("appCommand", commands[action], action === "install" ? "Download" : action === "stop" ? "Square" : "Play", k + ":" + action) : `<small>Порт ${a.port}</small>`}</div></section>`;
    })
    .join("");
  return (
    callout(
      "Boxes",
      "Магазин приложений",
      "Изолированные контейнеры Docker с локальным доступом",
      hostStatus(),
    ) +
    `<div class="equal">${tiles}</div>` +
    agentNote() +
    (history.length
      ? block(
          "Последние операции",
          "",
          history
            .map(
              (h) =>
                `<div class="item"><div class="grow">${esc(catalog[h.app]?.name)} · ${esc(commands[h.action])}<small>${fmt(h.ts)}</small></div>${badge(h.state === "running" ? "Выполняется" : states[h.state] || "—", "gray")}</div>`,
            )
            .join(""),
        )
      : "")
  );
}
function system() {
  const h = info.host,
    rows = h.report.disks || [],
    users = info.users.filter((u) => !u.admin);
  return (
    callout(
      "ServerCog",
      "Локальный сервер",
      h.seen
        ? "Последний отчёт " + fmt(h.seen)
        : "Дисковые операции подтверждаются в консоли Debian",
      hostStatus(),
    ) +
    `<div class="equal">${block("RAID и ZFS", symbol("Database", "blue"), note("Расчёт объёма и подготовка команды для чистых дисков одинаковой ёмкости.") + btn("plan", "Рассчитать массив", "SlidersHorizontal"))}
 ${block("Сетевые папки", symbol("Network", "orange"), note("Общая папка по SMB, NFS и SFTP для доверенной локальной сети.") + (h.report.shares || []).map((s) => badge(esc(s))).join(" ") + btn("sharePlan", "Подготовить команду", "FolderPlus"))}</div>` +
    block(
      "Проверки SMART",
      btn("diskPlan", "Добавить диск", "Plus"),
      note(
        "Короткий тест в воскресенье с 02:00, длинный в первый день месяца с 03:00. В день длинного теста короткий пропускается.",
      ) +
        rows
          .map(
            (d) =>
              `<div class="item wrap">${symbol("HardDrive")}<div class="grow"><strong>${esc(d.id)}</strong><small>${esc(d.result || "Нет результата самотеста")} · ${esc(d.last || "Ещё не запускался")}</small></div>${d.temp != null ? esc(d.temp) + " °C" : ""}${d.error || d.passed == null ? badge("Нет данных", "gray") : d.passed ? badge("SMART OK") : badge("Внимание", "rose")}</div>`,
          )
          .join(""),
    ) +
    block(
      "Mango Ecosystem",
      badge(
        h.identity ? "Mango ID подключён" : "Локальный вход",
        h.identity ? "teal" : "gray",
      ),
      note(
        "Вход по Mango ID доступен обычным пользователям после привязки идентификатора. Администратор входит по локальному паролю.",
      ) +
        btn("ssoInfo", "Настройка входа", "KeyRound") +
        users
          .map(
            (u) =>
              `<div class="item wrap">${symbol("UserRound", "gray")}<div class="grow"><strong>${esc(u.name)}</strong><small>${h.linked.includes(u.name) ? "Mango ID" : "Локальная запись"}</small></div>${h.linked.includes(u.name) ? btn("unlink", "Отвязать", "Unplug", u.name) : h.identity ? btn("linkId", "Привязать", "Link", u.name) : ""}</div>`,
          )
          .join(""),
    ) +
    agentNote()
  );
}
const prefix = "cd /opt/mango-nas\nsudo python3 hostctl.py ";
function showPlan(title, cmd, detail) {
  dialog(
    title,
    note(detail) +
      cli(prefix + cmd) +
      note(
        "Сначала проверьте план в консоли сервера. Для выполнения добавьте флаг --apply и подтвердите операцию.",
      ),
  );
  return true;
}
Object.assign(actions, {
  album: (k) => go("files", k, "Фото с телефона"),
  agent: () =>
    dialog(
      "Агент сервера",
      note(
        "Выполняется на хосте из защищённого каталога /opt/mango-nas. Перед запуском установите службы по инструкции docs/HOST.md.",
      ) +
        cli(
          prefix +
            "setup\nsudo docker compose up -d --no-build\nsudo systemctl enable --now mango-agent.timer",
        ),
    ),
  appDetails: (k) => {
    const a = info.host.catalog[k];
    dialog(
      a.name,
      note(a.description) +
        cli(a.image) +
        (a.local
          ? note("Сначала загрузите проверенный образ или соберите его из каталога mango-ai-workspace на сервере.") +
            cli("docker build -t mango-ai-workspace:0.1.0 .") +
            note("После установки создайте первого пользователя на сервере. Для терминала запустите исполнитель из каталога исходников.") +
            cli("docker exec -it mango-store-workspace python manage.py user maria\npython3 worker.py --container mango-store-workspace")
          : "") +
        note(
          "Порт привязан к 127.0.0.1 сервера. С другого компьютера откройте SSH-туннель и перейдите по локальному адресу.",
        ) +
        cli(
          `ssh -L ${a.port}:127.0.0.1:${a.port} user@server\nhttp://127.0.0.1:${a.port}`,
        ) +
        note(
          a.volume
            ? "Данные сохраняются в томе mango-store-" + k
            : "У приложения нет постоянного тома.",
        ),
    );
  },
  appCommand: (id) => {
    const [app, action] = id.split(":"),
      a = info.host.catalog[app];
    dialog(
      a.name,
      note(
        action === "install"
          ? a.local
            ? "Нужен локальный образ из описания. Агент создаст отдельный том с данными Workspace."
            : "Агент загрузит контейнер из Docker Hub. Проверьте свободное место и лицензию приложения."
          : "Изменить состояние контейнера на сервере?",
      ) + cli(a.image),
      commands[action],
      () => api("store", { app, action }),
    );
  },
  plan: () =>
    dialog(
      "Расчёт массива",
      choice("Схема", "layout", {
        raid1: "Linux RAID 1",
        raid5: "Linux RAID 5",
        raid6: "Linux RAID 6",
        mirror: "ZFS Mirror",
        raidz1: "ZFS RAIDZ1",
        raidz2: "ZFS RAIDZ2",
      }) +
        input(
          "Название",
          "label",
          "tank",
          'required pattern="[a-z][a-z0-9_]{1,20}"',
        ) +
        input(
          "Количество дисков",
          "count",
          2,
          "type=number min=2 max=16 required",
        ) +
        input(
          "Размер одного диска, ТБ",
          "size",
          4,
          "type=number min=0.01 step=0.01 max=1000 required",
        ),
      "Рассчитать",
      (d) => {
        const min = {
            raid1: 2,
            mirror: 2,
            raid5: 3,
            raid6: 4,
            raidz1: 3,
            raidz2: 4,
          }[d.layout],
          n = Number(d.count);
        if (n < min)
          throw Error("Для этой схемы нужно минимум " + min + " диска");
        const useful = min === 2 ? 1 : n - min + 2;
        return showPlan(
          "До " + Number((useful * d.size).toFixed(2)) + " ТБ",
          `pool ${d.layout} ${d.label} ` +
            Array.from(
              { length: n },
              (_, i) => "/dev/disk/by-id/DISK_" + (i + 1),
            ).join(" "),
          "Оценка до накладных расходов. Подставьте реальные by-id. Создание уничтожит данные на выбранных носителях. RAID не заменяет резервные копии.",
        );
      },
    ),
  sharePlan: () =>
    dialog(
      "Сетевая папка",
      input(
        "Имя",
        "label",
        "family",
        'required pattern="[a-z][a-z0-9_]{1,19}"',
      ) +
        input(
          "Частная сеть IPv4",
          "lan",
          "192.168.1.0/24",
          'required pattern="[0-9.]+/[0-9]{2}"',
        ),
      "Показать план",
      (d) =>
        showPlan(
          "Папка mango_" + d.label,
          `share ${d.label} ${d.lan}`,
          "Будет создан отдельный логин nas_" +
            d.label +
            " и каталог в /srv/mango-network. NFS доверяет всем устройствам выбранной сети.",
        ),
    ),
  diskPlan: () =>
    showPlan(
      "Расписание SMART",
      "smart-add /dev/disk/by-id/DISK_ID",
      "Укажите постоянный by-id диска с поддержкой SMART. Сверьте серийный номер.",
    ),
  ssoInfo: () =>
    dialog(
      "Подключение Mango ID",
      note(
        "Зарегистрируйте конфиденциальный OIDC-клиент в Mango ID с адресом возврата https://nas.example.org/auth/callback. Задайте в .env идентификатор, секрет и адреса, включите HTTPS, пересоздайте контейнер.",
      ) +
        cli(
          "NAS_HTTPS=1\nMANGO_ORIGIN=https://nas.example.org\nMANGO_ISSUER=https://id.mangoecosystem.ru/realms/mango-ecosystem\nMANGO_CLIENT_ID=mango-nas\nMANGO_CLIENT_SECRET=…",
        ),
    ),
  linkId: (name) =>
    dialog(
      "Привязка · " + name,
      input(
        "Идентификатор sub в Mango ID",
        "subject",
        "",
        'required maxlength="255"',
      ) +
        note(
          "Сверьте идентификатор у администратора Mango ID. Текущие сеансы пользователя будут закрыты.",
        ),
      "Привязать",
      (d) => api("link", { name, ...d }),
    ),
  unlink: (name) =>
    dialog(
      "Отвязать Mango ID",
      note("Сеансы " + name + " будут закрыты."),
      "Отвязать",
      () => api("link", { name, subject: "" }),
    ),
});
setInterval(() => {
  if (
    info &&
    view === "store" &&
    !modal.open &&
    !document.hidden &&
    info.host?.commands.some((c) => ["queued", "running"].includes(c.state))
  )
    refresh();
}, 5000);
refresh();
