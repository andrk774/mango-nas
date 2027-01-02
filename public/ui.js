"use strict";
const $ = (q) => document.querySelector(q),
  app = $("#app"),
  modal = $("#modal"),
  toast = $("#toast");
const esc = (x) =>
  String(x ?? "").replace(
    /[&<>"']/g,
    (k) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        k
      ],
  );
const ico = (name, n = 19) =>
  `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" width="${n}" height="${n}" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8">${shapes[name]}</svg>`;
const fmt = (s) =>
  new Date(s * 1000).toLocaleString("ru-RU", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
const bytes = (n) => {
  if (n == null) return "Нет данных";
  let i = 0;
  while (n >= 1024 && i < 5) {
    n /= 1024;
    i++;
  }
  return (
    n.toLocaleString("ru-RU", { maximumFractionDigits: i ? 1 : 0 }) +
    " " +
    ["Б", "КБ", "МБ", "ГБ", "ТБ", "ПБ"][i]
  );
};
const human = (n) =>
  n < 60
    ? n + " с"
    : n < 3600
      ? Math.floor(n / 60) + " мин"
      : n < 86400
        ? Math.floor(n / 3600) + " ч " + Math.floor((n % 3600) / 60) + " мин"
        : Math.floor(n / 86400) + " дн.";
const btn = (a, label, ic, id = "", cls = "soft") =>
  `<button type="button" class="${cls}" data-act="${a}" data-id="${esc(id)}">${ic ? ico(ic, 17) : ""}${esc(label)}</button>`;
const only = (a, label, ic, id = "") =>
  `<button type="button" class="square" title="${esc(label)}" aria-label="${esc(label)}" data-act="${a}" data-id="${esc(id)}">${ico(ic)}</button>`;
const input = (label, key, value = "", attr = "required") =>
  `<label>${esc(label)}<input name="${key}" value="${esc(value)}" ${attr}></label>`;
const note = (t) => `<p class="muted">${esc(t)}</p>`;
const block = (title, act = "", body = "") =>
  `<section class="panel"><div class="line"><h2>${esc(title)}</h2>${act}</div>${body}</section>`;
const logo = `<div class="brand"><img src="/static/mango.svg" alt="">Mango <b>NAS</b></div>`;
const badge = (name, color = "teal") =>
  `<span class="badge ${color}">${esc(name)}</span>`;
const symbol = (icon, color = "teal") =>
  `<span class="symbol ${color}">${ico(icon, 21)}</span>`;
const blank = (str, icon = "FolderOpen") =>
  `<div class="blank">${ico(icon, 30)}<p>${esc(str)}</p></div>`;
const opts = (values, current) =>
  Object.entries(values)
    .map(
      ([v, t]) =>
        `<option value="${esc(v)}" ${v === current ? "selected" : ""}>${esc(t)}</option>`,
    )
    .join("");
let info,
  view = "home",
  slug = "",
  path = "",
  rows = [],
  search = "",
  remoteData,
  notice,
  cycle = 0;
const chosen = () => info.shares.find((s) => s.slug === slug);
const shareName = (k) => info.shares.find((s) => s.slug === k)?.title || k;
const join = (dir, n) => (dir ? dir + "/" + n : n);
const pages = {
  home: ["Обзор", "LayoutDashboard"],
  files: ["Мои файлы", "FolderOpen"],
  photos: ["Фото с телефона", "Images"],
  disks: ["Хранилище", "HardDrive"],
  backups: ["Резервные копии", "DatabaseBackup"],
  trash: ["Корзина", "Trash2"],
  store: ["Приложения", "Boxes"],
  system: ["Сервер", "ServerCog"],
  users: ["Пользователи", "Users"],
  network: ["Подключение", "Network"],
  truenas: ["TrueNAS", "Server"],
  events: ["Журнал", "History"],
};
const canSee = (k) =>
  info.user.admin ||
  ["home", "files", "photos", "network", "events"].includes(k);
function notify(s) {
  clearTimeout(notice);
  toast.textContent = s;
  toast.hidden = false;
  notice = setTimeout(() => (toast.hidden = true), 4300);
}
async function api(url, data, method = data ? "POST" : "GET") {
  const r = await fetch("/api/" + url, {
    method,
    headers: {
      "X-Mango": "1",
      ...(data && method === "POST"
        ? { "Content-Type": "application/json" }
        : {}),
    },
    body: method === "PUT" ? data : data ? JSON.stringify(data) : undefined,
  });
  const obj = await r.json().catch(() => ({}));
  if (!r.ok) {
    if (r.status === 401 && url !== "login") {
      signIn();
      return Promise.reject(Error("Войдите заново"));
    }
    throw Error(obj.detail || "Ошибка сервера");
  }
  return obj;
}
function form(selector, fn) {
  const f = $(selector);
  f.onsubmit = async (e) => {
    e.preventDefault();
    const b = f.querySelector("button[type=submit]"),
      error = f.querySelector(".error");
    if (b.disabled) return;
    error.textContent = "";
    b.disabled = true;
    try {
      await fn(Object.fromEntries(new FormData(f)), f);
    } catch (e) {
      if (f.isConnected) error.textContent = e.message;
      else notify(e.message);
    } finally {
      b.disabled = false;
    }
  };
}
const submit = (label, cls = "primary") =>
  `<p class="error" role="alert"></p><button type="submit" class="${cls}">${esc(label)}</button>`;
function dialog(title, fields, label, fn, cls = "primary") {
  NasPreview.close();
  modal.innerHTML = `<div class="line"><h2>${esc(title)}</h2>${only("close", "Закрыть", "X")}</div><form id="edit">${fields}${label ? submit(label, cls) : ""}</form>`;
  if (!modal.open) modal.showModal();
  if (!fn) $("#edit").onsubmit = (e) => e.preventDefault();
  if (fn)
    form("#edit", async (d, f) => {
      const keep = await fn(d, f);
      if (keep !== true && f.isConnected) modal.close();
      await refresh();
    });
}
modal.addEventListener("close", () => {
  // close is queued by the browser: it may belong to a previous use of this dialog.
  if (modal.open) return;
  NasPreview.close();
  modal.replaceChildren();
});
function signIn() {
  info = null;
  remoteData = null;
  modal.close();
  rows = [];
  slug = path = search = "";
  view = "home";
  cycle++;
  app.innerHTML = `<div class="login"><div class="intro">${logo}<img src="/static/box.svg" alt=""><div><h1>Ваши файлы.<br>Ваш сервер.</h1><p>Личное пространство для хранения данных</p></div></div><section><form id="login"><img class="mark" width="44" src="/static/mango.svg" alt=""><h1>Вход в Mango NAS</h1>${note("Используйте учётную запись вашего сервера.")}${input("Логин", "name", "", "required autocomplete=username autocapitalize=none maxlength=32")}${input("Пароль", "password", "", "required type=password autocomplete=current-password maxlength=128")}${submit("Войти")}</form></section></div>`;
  api("identity")
    .then((r) => {
      if (r.enabled)
        $("#login")?.insertAdjacentHTML(
          "beforeend",
          `<a class="id-login" href="/auth/start">Войти через Mango ID</a>`,
        );
    })
    .catch(() => {});
  form("#login", async (d) => {
    await api("login", d);
    await refresh();
  });
}
function menu() {
  return Object.entries(pages)
    .filter(([k]) => canSee(k))
    .map(
      ([k, [title, ic]]) =>
        (k === "store" || (!info.user.admin && k === "network")
          ? "<small>УПРАВЛЕНИЕ</small>"
          : "") + btn("nav", title, ic, k, view === k ? "active" : ""),
    )
    .join("");
}
function shell(content) {
  const me = info.user;
  if (me.admin && info.backupVolume === null)
    content =
      '<p class="error" role="alert">Том для копий недоступен. Проверьте подключение диска и права доступа, затем обновите страницу.</p>' +
      content;
  app.innerHTML = `<div class="frame"><button class="veil" data-act="menu" aria-label="Закрыть меню"></button>
 <aside>${logo}<nav>${menu()}</nav><div class="sidefoot"><div class="node">${ico("Server", 20)}<div><strong>${esc(info.server)}</strong><small><i class="dot"></i> В сети</small></div></div><span>Mango NAS · 0.2.1</span></div></aside>
 <main><header><div class="tools"><span class="burger">${only("menu", "Меню", "Menu")}</span><div><h1>${pages[view][0]}</h1><p class="today">${new Date(info.time * 1000).toLocaleDateString("ru-RU", { weekday: "long", day: "numeric", month: "long", year: "numeric" })}</p></div></div>
 <div class="tools">${only("refresh", "Обновить", "RefreshCw")}<button data-act="profile" type="button" class="profile" aria-label="Профиль"><span class="avatar">${esc(me.name[0].toUpperCase())}</span><span><strong>${esc(me.name)}</strong><small>${me.admin ? "Администратор" : "Пользователь"}</small></span>${ico("ChevronDown", 16)}</button></div></header><div id="content">${content}</div></main></div>`;
}
function usage(disk, label) {
  if (!disk)
    return block(label, badge("Недоступен", "rose"), note("Нет данных о свободном месте."));
  const ratio = Math.round((100 * disk.used) / Math.max(1, disk.total));
  return block(
    label,
    only("nav", "Хранилище", "ArrowUpRight", "disks"),
    `<div class="usage ${ratio >= 90 ? "warning" : ""}"><div class="ring" style="--amount:${ratio}%"><div><b>${ratio}%</b><small>занято</small></div></div><div class="legend">${[
      ["Занято", disk.used],
      ["Свободно", disk.free],
      ["Всего", disk.total],
    ]
      .map(
        ([t, n]) =>
          `<div><small>${t}</small><strong>${bytes(n)}</strong></div>`,
      )
      .join("")}</div></div>`,
  );
}
function shares(list) {
  return list.length
    ? `<div class="tiles">${list.map((s) => `<button class="tile ${s.color}" data-act="open" data-id="${s.slug}"><div class="line"><span class="folder">${ico(s.icon, 21)}</span>${ico("ArrowUpRight", 18)}</div><h3>${esc(s.title)}</h3><small>${bytes(s.used)} ${s.quota ? "из " + bytes(s.quota) : " · " + filesLabel(s.files)}${s.mode === "ro" ? " · Чтение" : ""}</small></button>`).join("")}</div>`
    : blank(
        info.user.admin
          ? "Создайте первую общую папку."
          : "Обратитесь к администратору за доступом к папке.",
      );
}
function events(list) {
  return (
    list
      .map(
        (e) =>
          `<div class="item">${symbol(e.action.includes("копи") ? "DatabaseBackup" : e.action.includes("Вход") ? "KeyRound" : e.action.includes("корзин") ? "Trash2" : e.action.includes("Загрузка") ? "CloudUpload" : "Activity", e.action.includes("Ошибка") ? "rose" : "gray")}<div class="grow"><strong>${esc(e.action)}</strong><small>${esc([e.name, shareName(e.slug), e.detail].filter(Boolean).join(" · "))}</small></div><time>${fmt(e.time)}</time></div>`,
      )
      .join("") || blank("Событий пока нет", "History")
  );
}
const newShare = () =>
  info.user.admin ? btn("share", "Новая папка", "Plus", "", "text") : "";
const jobNames = {
  backup: "Резервная копия",
  verify: "Проверка SHA-256",
  restore: "Восстановление",
};
const stateNames = {
  failed: "Ошибка",
  queued: "В очереди",
  running: "Выполняется",
  done: "Готово",
};
function latest() {
  const jobs = info.jobs.filter((j) => j.kind === "backup"),
    ok = jobs.find((j) => j.state === "done"),
    active = jobs.find((j) => ["queued", "running"].includes(j.state));
  const schedules = info.shares.filter((s) => s.daily).length;
  return `<div class="protect">${symbol(ok ? "ShieldCheck" : "DatabaseBackup")}<div class="grow"><strong>${active ? "Создаём копию" : jobs[0]?.state === "failed" ? "Ошибка копирования" : ok ? "Копия создана" : "Копий пока нет"}</strong><small>${ok ? "Последняя · " + fmt(ok.done) : "Выберите папку для копирования"}</small></div></div>
 ${ok ? `<div class="line meta">Последняя папка <b>${esc(shareName(ok.slug))}</b></div>` : ""}
 <div class="line meta">Расписание <b>${schedules ? "Ежедневно · " + schedules : "Выключено"}</b></div>${info.shares.length ? btn("backup", "Создать копию", "DatabaseBackup", "", "outline full") : ""}`;
}
function quantity(n, one, few, many) {
  if (n == null) return "—";
  return (
    n +
    " " +
    (n % 100 >= 11 && n % 100 <= 14
      ? many
      : n % 10 === 1
        ? one
        : [2, 3, 4].includes(n % 10)
          ? few
          : many)
  );
}
const filesLabel = (n) => quantity(n, "файл", "файла", "файлов");
function home() {
  const count = info.shares.reduce((a, s) => a + (s.files || 0), 0);
  return `<div class="highlights"><section class="hero"><img src="/static/box.svg" alt=""><div class="status"><i class="dot"></i> В сети</div><h2>${esc(info.server)}</h2><p>${quantity(info.shares.length, "папка", "папки", "папок")} · ${filesLabel(count)}</p>${btn("nav", "Открыть файлы", "FolderOpen", "files", "sun")}</section>
 ${info.volume ? usage(info.volume, "Место на томе") : block("Подключение", ico("Network"), note("Подключите папки по WebDAV с помощью персонального ключа.") + btn("nav", "Настроить", "KeyRound", "network", "outline"))}</div>
 <div class="line sectiontitle"><h2>Общие папки</h2>${newShare()}</div>${shares(info.shares.slice(0, 4))}${info.shares.length > 4 ? btn("nav", "Все папки", "ChevronRight", "files", "text") : ""}
 <div class="${info.user.admin ? "highlights" : ""} lower">${block("Последние события", btn("nav", "Все события", "ArrowUpRight", "events", "text"), events(info.events.slice(0, 4)))}${info.user.admin ? block("Резервные копии", only("nav", "Все копии", "ArrowUpRight", "backups"), latest()) : ""}</div>`;
}
function files(res) {
  const s = chosen();
  if (!s)
    return `<div class="line sectiontitle"><h2>Общие папки</h2>${newShare()}</div>${shares(info.shares)}`;
  const write = s.mode === "rw",
    names = path ? path.split("/") : [];
  rows = res.items;
  return `<section class="panel"><div class="line wrap"><div class="crumb">${btn("nav", "Папки", "Folder", "files", "text")}${[s.title, ...names].map((n, i) => ico("ChevronRight", 15) + btn("dir", n, "", names.slice(0, i).join("/"), "text")).join("")}</div><div class="tools">${write ? btn("mkdir", "Каталог", "FolderPlus") + btn("upload", "Загрузить", "CloudUpload", "", "primary") : badge("Только чтение", "blue")}</div></div>
 <form id="find">${ico("Search", 18)}<input name="q" placeholder="Поиск в этой папке и вложенных каталогах" aria-label="Поиск" value="${esc(search)}">${search ? only("reset", "Очистить", "X") : ""}<button type="submit" class="text">Найти</button></form>
 ${res.more ? note("Показаны первые 500 результатов. Уточните поиск.") : ""}
 ${rows.map((e, i) => `<div class="item">${symbol(e.dir ? "Folder" : "File", e.dir ? "orange" : "blue")}<div class="grow">${e.dir ? btn("dir", e.name, "", e.path, "filelink") : `<a class="filelink" download href="${fileUrl(e)}">${esc(e.name)}</a>`}<small>${search ? esc(e.path) + " · " : ""}${e.dir ? "Каталог" : bytes(e.bytes)} · ${fmt(e.modified)}</small></div><div class="mini">${e.dir ? only("dir", "Открыть", "ChevronRight", e.path) : `<a class="square" download href="${fileUrl(e)}" title="Скачать" aria-label="Скачать">${ico("Download")}</a>`}${!e.dir && NasPreview.kind(e.name) ? only("preview", "Просмотр", "File", i) : ""}${write ? only("rename", "Переименовать", "Pencil", i) + only("trash", "В корзину", "Trash2", i) : ""}</div></div>`).join("") || blank(search ? "Совпадений нет" : "Папка пуста")}</section>`;
}
function fileUrl(e) {
  return "/api/download/" + slug + "?path=" + encodeURIComponent(e.path);
}
function smartPanel() {
  return block(
    "Состояние диска",
    btn("smart", "Открыть отчёт", "Activity"),
    note(
      "Загрузите JSON-отчёт smartctl. Анализ выполняется в браузере. Отчёт не отправляется на сервер.",
    ) + '<div id="smart-report"></div>',
  );
}
function showSmart(j) {
  if (!Array.isArray(j?.json_format_version) || !j.smartctl)
    throw Error("Нужен JSON из smartctl -a -j.");
  const passed = j.smart_status?.passed;
  const temp = j.temperature?.current,
    hours = j.power_on_time?.hours;
  const bad =
    j.ata_smart_attributes?.table?.filter(
      (x) => [5, 197, 198].includes(x.id) && x.raw?.value > 0,
    ) || [];
  const errors = j.nvme_smart_health_information_log?.media_errors;
  const attention = passed === false || bad.length || errors > 0;
  const label = attention
    ? "Нужна проверка"
    : passed === true
      ? "SMART пройден"
      : "Статус неизвестен";
  return (
    `<div class="item wrap">${symbol("HardDrive", attention ? "rose" : "gray")}<div class="grow"><strong>${esc(j.model_name || j.device?.name || "Диск")}</strong><small>${typeof temp === "number" ? temp + " °C" : "Температура неизвестна"} · ${typeof hours === "number" ? hours + " ч" : "Наработка неизвестна"}${j.local_time?.time_t ? " · " + fmt(j.local_time.time_t) : ""}</small></div>${badge(label, attention ? "rose" : passed === true ? "teal" : "gray")}</div>` +
    bad.map((x) => note(x.name + " · " + x.raw.value)).join("") +
    (errors > 0 ? note("Ошибки носителя NVMe · " + errors) : "")
  );
}
function disks() {
  return (
    `<div class="equal">${usage(info.volume, "Файловый том")}${usage(info.backupVolume, "Том для копий")}</div>${info.sameDevice ? note("Данные и копии находятся на одной файловой системе. Для защиты от потери диска перенесите копии на другой носитель.") : ""}` +
    block(
      "Папки и квоты",
      newShare(),
      info.shares
        .map(
          (s) =>
            `<div class="item">${symbol(s.icon, s.color)}<div class="grow"><strong>${esc(s.title)}</strong><small>${bytes(s.used)} · ${s.quota ? "Лимит " + bytes(s.quota) : "Без квоты"} · /${s.slug}</small></div>${only("quota", "Квота и расписание", "Settings", s.slug)}</div>`,
        )
        .join("") || blank("Нет папок"),
    ) +
    smartPanel() +
    block(
      "Сервис",
      badge("В сети"),
      note(
        "Mango NAS 0.2.1 · Время работы " +
          human(info.uptime) +
          " · Лимит загрузки " +
          bytes(info.limit) +
          " на файл. Показатели томов включают данные других приложений на той же файловой системе.",
      ),
    )
  );
}
function backups() {
  return (
    block(
      "Копирование по расписанию",
      info.shares.length
        ? btn("backup", "Создать копию", "Plus", "", "primary")
        : "",
      note(
        "Архивы ZIP со всеми файлами выбранной папки. Расписание работает в 00:00 UTC. Архивы остаются до ручного удаления на сервере.",
      ) +
        info.shares
          .map(
            (s) =>
              `<div class="item">${symbol(s.icon, s.color)}<div class="grow"><strong>${esc(s.title)}</strong><small>${s.daily ? "Следующая копия · " + fmt(s.next) : "Только вручную"}</small></div>${only("quota", "Расписание и квота", "CalendarDays", s.slug)}${only("backup", "Создать копию", "DatabaseBackup", s.slug)}</div>`,
          )
          .join(""),
    ) +
    block(
      "История заданий",
      only("refresh", "Обновить", "RefreshCw"),
      info.jobs
        .map(
          (j) =>
            `<div class="item wrap">${symbol(j.kind === "restore" ? "RotateCcw" : "DatabaseBackup", j.state === "failed" ? "rose" : "gray")}<div class="grow"><strong>${esc(shareName(j.slug))} · ${jobNames[j.kind]}</strong><small>${fmt(j.created)} · ${j.size ? bytes(j.size) + " · " : ""}${esc(j.detail || j.actor)}</small></div>${badge(stateNames[j.state], j.state === "failed" ? "rose" : j.state === "done" ? "teal" : "orange")}${j.file ? `<div class="mini"><a href="/api/archive/${j.id}" class="square" title="Скачать ZIP" aria-label="Скачать ZIP" download>${ico("Download")}</a>${only("verify", "Проверить", "ShieldCheck", j.id)}${only("restore", "Восстановить", "RotateCcw", j.id)}</div>` : ""}</div>`,
        )
        .join("") || blank("Заданий пока нет", "DatabaseBackup"),
    )
  );
}
function users() {
  return block(
    "Учётные записи",
    btn("user", "Добавить", "UserPlus", "", "primary"),
    info.users
      .map(
        (u) =>
          `<div class="item">${symbol(u.admin ? "ShieldCheck" : "UserRound", u.admin ? "teal" : "blue")}<div class="grow"><strong>${esc(u.name)}</strong><small>${u.admin ? "Администратор" : "Папок в доступе · " + Object.keys(u.access).length}${u.has_dav ? " · WebDAV" : ""}</small></div>${badge(u.enabled ? "Активен" : "Отключён", u.enabled ? "teal" : "gray")}${!u.admin ? only("user", "Изменить права", "Settings", u.name) : ""}</div>`,
      )
      .join(""),
  );
}
function network() {
  return (
    block(
      "Сетевой доступ WebDAV",
      badge(
        info.user.has_dav ? "Ключ активен" : "Нет ключа",
        info.user.has_dav ? "teal" : "gray",
      ),
      note(
        "В клиенте WebDAV укажите адрес, логин и отдельный ключ. При удалённом подключении используйте HTTPS или защищённый туннель.",
      ) +
        `<div class="address"><code>${esc(location.origin)}/dav/</code>${only("copy", "Скопировать адрес", "Copy")}</div><p>Логин <strong>${esc(info.user.name)}</strong></p><div class="tools wrap">${btn("renew", info.user.has_dav ? "Заменить ключ" : "Создать ключ", "KeyRound", "", "primary")}${info.user.has_dav ? btn("revoke", "Отозвать", "X") : ""}</div>`,
    ) +
    block(
      "Доступные пути",
      ico("Network"),
      info.shares
        .map(
          (s) =>
            `<div class="item">${symbol(s.icon, s.color)}<div class="grow"><strong>${esc(s.title)}</strong><small>/dav/${s.slug}/</small></div>${badge(s.mode === "ro" ? "Чтение" : "Чтение и запись", "gray")}</div>`,
        )
        .join("") +
        note(
          "Поддерживаются просмотр, скачивание, добавление новых файлов и папок, удаление в корзину. Для переименования используйте панель.",
        ),
    )
  );
}
function trash() {
  return block(
    "Удалённые объекты",
    badge(info.trash.length + " шт.", "gray"),
    note(
      "Восстановление возвращает объект на прежнее место. Для этого родительская папка должна существовать, а имя быть свободным.",
    ) +
      (info.trash
        .map(
          (t) =>
            `<div class="item">${symbol("Trash2", "gray")}<div class="grow"><strong>${esc(shareName(t.slug) + " / " + t.path)}</strong><small>${esc(t.actor)} · ${fmt(t.at)}</small></div>${only("undo", "Восстановить", "RotateCcw", t.id)}${only("purge", "Удалить навсегда", "Trash2", t.id)}</div>`,
        )
        .join("") || blank("Корзина пуста")),
  );
}
function truenas() {
  const r = remoteData;
  if (!info.remote.connected)
    return block(
      "Подключение TrueNAS 25.10",
      badge("Не настроено", "gray"),
      note(
        "Для подключения задайте TRUENAS_HOST и TRUENAS_KEY в файле .env на сервере, затем пересоздайте контейнер. Ключ не передаётся в браузер.",
      ) +
        note(
          "Панель сможет показывать пулы ZFS, диски, общие ресурсы SMB, расписания очистки данных scrub, наборы данных и приложения. Управляющие команды требуют отдельного разрешения.",
        ) +
        `<a class="outline" href="https://api.truenas.com/v25.10/" target="_blank" rel="noreferrer">Документация API ${ico("ArrowUpRight", 16)}</a>`,
    );
  if (!r)
    return block(
      "TrueNAS",
      btn("refresh", "Обновить", "RefreshCw"),
      note("Получаем сведения с сервера…"),
    );
  return Object.entries({
    "pool.query": "Пулы ZFS",
    "disk.query": "Диски",
    "pool.dataset.query": "Наборы данных",
    "pool.scrub.query": "Проверки ZFS",
    "sharing.smb.query": "Общие папки SMB",
    "app.query": "Приложения",
  })
    .map(([k, t]) =>
      block(
        t,
        "",
        r.unavailable.includes(k)
          ? note("Метод недоступен. Проверьте права API.")
          : r[k]
              .map((o) => {
                let target = o.id || o.name || o.pool_name;
                let status = [
                  o.type,
                  o.model,
                  o.status,
                  o.state,
                  o.size != null ? bytes(o.size) : null,
                  o.free != null ? "Свободно " + bytes(o.free) : null,
                  o.enabled != null
                    ? o.enabled
                      ? "Включено"
                      : "Отключено"
                    : null,
                  o.threshold ? "Порог " + o.threshold + " дн." : null,
                ]
                  .filter(Boolean)
                  .join(" · ");
                let ctl = "";
                if (
                  k === "app.query" &&
                  r.apps.includes(o.id) &&
                  ["RUNNING", "STOPPED"].includes(o.state)
                )
                  ctl =
                    o.state === "RUNNING"
                      ? btn("stop", "Остановить", "Square", o.id)
                      : btn("start", "Запустить", "Play", o.id);
                if (k === "pool.dataset.query" && r.datasets.includes(o.id))
                  ctl = btn("snapshot", "Снимок", "Plus", o.id);
                return `<div class="item">${symbol("Database", "gray")}<div class="grow"><strong>${esc(k === "pool.query" ? o.name : target)}</strong><small>${esc(status)}</small></div>${ctl}</div>`;
              })
              .join("") || note("Список пуст."),
      ),
    )
    .join("");
}
async function refresh() {
  const seq = ++cycle;
  try {
    const data = await api("status");
    if (seq !== cycle) return;
    info = data;
    if (!canSee(view)) view = "home";
    let res;
    if (view === "files" && chosen())
      res = await api(
        "files/" + slug + "?" + new URLSearchParams({ path, q: search }),
      );
    if (seq !== cycle) return;
    if (view === "truenas") {
      remoteData = null;
      shell(truenas());
      if (info.remote.connected) remoteData = await api("truenas");
    }
    if (seq !== cycle) return;
    shell(
      {
        home,
        photos,
        system,
        store,
        files,
        disks,
        backups,
        users,
        network,
        trash,
        truenas,
        events: () =>
          block(
            "Действия за последнее время",
            badge("До 150 событий", "gray"),
            events(info.events),
          ),
      }[view](res),
    );
    if (view === "photos" && $("#sync")) bindPhotos();
    if ($("#find"))
      $("#find").onsubmit = (e) => {
        e.preventDefault();
        search = e.target.elements.q.value;
        refresh();
      };
  } catch (e) {
    if (seq !== cycle) return;
    if (info)
      shell(
        block(
          "Не удалось обновить страницу",
          btn("refresh", "Повторить", "RefreshCw"),
          note(e.message) + btn("nav", "К обзору", "ArrowLeft", "home", "text"),
        ),
      );
    else {
      signIn();
      notify(e.message);
    }
  }
}
function go(page, k = "", dir = "") {
  view = page;
  slug = k;
  path = dir;
  search = "";
  scrollTo(0, 0);
  return refresh();
}
const choice = (text, k, items, selected) =>
  `<label>${esc(text)}<select name="${k}">${opts(items, selected)}</select></label>`;
const quotaField = (q) =>
  input(
    "Квота в МиБ · 0 без лимита",
    "quota",
    q / 1048576,
    "required type=number min=0 max=1099511627776",
  );
const check = (label, k, b) =>
  `<label class="check"><input type="checkbox" name="${k}" ${b ? "checked" : ""}>${esc(label)}</label>`;
const pathField = (value = "") =>
  input("Название", "name", value, "required maxlength=180 autocomplete=off");
function command(a, id) {
  let description = {
    start: "Запустить приложение",
    stop: "Остановить приложение",
    snapshot: "Создать снимок ZFS",
  }[a];
  dialog(
    description,
    note(description + " «" + id + "» на сервере TrueNAS?"),
    "Подтвердить",
    async () => notify((await api("truenas/" + a, { target: id })).message),
  );
}
function keyDialog() {
  dialog(
    "Ключ WebDAV",
    note(
      "Новый ключ заменит прежний. Сохраните его сразу. Повторно увидеть ключ нельзя.",
    ),
    "Создать ключ",
    async () => {
      const { key } = await api("key/renew", {});
      dialog(
        "Сохраните ключ",
        input("Ключ для подключения", "key", key, "readonly") +
          note("Не передавайте этот ключ другим людям."),
      );
      return true;
    },
  );
}
const actions = {
  preview: (index) => {
    const file=rows[Number(index)];if(!file||file.dir)return;
    const origin=document.activeElement, position=scrollY;
    dialog(file.name, '<div id="preview-content"></div><p><a download href="'+fileUrl(file)+'">Скачать файл</a></p>');
    NasPreview.show($("#preview-content"),{name:file.name,url:fileUrl(file),key:info.user.name+"/"+slug+"/"+file.path});
    modal.addEventListener("close",()=>{if(modal.open)return;if(origin?.isConnected)origin.focus({preventScroll:true});scrollTo(0,position);},{once:true});
  },
  menu: () => $(".frame").classList.toggle("show"),
  close: () => modal.close(),
  nav: (k) => go(k),
  open: (k) => go("files", k),
  dir: (k) => go("files", slug, k),
  reset: () => go("files", slug, path),
  refresh,
  profile: () =>
    dialog(
      info.user.name,
      note(info.server) +
        btn("password", "Изменить пароль", "Lock") +
        btn("logout", "Выйти из аккаунта", "LogOut", "", "danger"),
    ),
  logout: async () => {
    await api("logout", {});
    signIn();
  },
  password: () =>
    dialog(
      "Изменить пароль",
      input(
        "Действующий пароль",
        "old",
        "",
        "required type=password autocomplete=current-password",
      ) +
        input(
          "Новый пароль",
          "password",
          "",
          "required type=password minlength=12 maxlength=128 autocomplete=new-password",
        ) +
        note(
          "Вы выйдете из аккаунта на всех устройствах. Ключ WebDAV будет отозван.",
        ),
      "Сохранить",
      async (d) => {
        await api("password", d);
        signIn();
      },
    ),
  share: () =>
    dialog(
      "Новая общая папка",
      input(
        "Название",
        "title",
        "",
        "required maxlength=60 placeholder=Документы",
      ) +
        input(
          "Сетевое имя",
          "slug",
          "",
          'required pattern="[a-z][a-z0-9_\\-]{1,31}" placeholder=documents',
        ) +
        `<div class="equal">${choice("Значок", "icon", { Folder: "Папка", FileText: "Документы", Images: "Фото", Film: "Кино", Music: "Музыка", Archive: "Архив", CodeXml: "Проект" })}${choice("Цвет", "color", { teal: "Мятный", blue: "Синий", orange: "Оранжевый", violet: "Фиолетовый", rose: "Розовый" })}</div>` +
        quotaField(0) +
        note("Сначала папка доступна только администраторам."),
      "Создать",
      async (d) => {
        await api("shares", { ...d, quota: +d.quota * 1048576 });
        notify("Общая папка создана");
      },
    ),
  quota: (id) => {
    const s = info.shares.find((s) => s.slug === id);
    dialog(
      s.title,
      quotaField(s.quota) +
        check("Копировать ежедневно в 00:00 UTC", "daily", s.daily),
      "Сохранить",
      (d) =>
        api("shares/" + id, { quota: +d.quota * 1048576, daily: !!d.daily }),
    );
  },
  mkdir: () =>
    dialog("Создать каталог", pathField(), "Создать", (d) =>
      api("files/" + slug + "/mkdir", { path: join(path, d.name) }),
    ),
  rename: (i) =>
    dialog("Переименовать", pathField(rows[i].name), "Сохранить", (d) =>
      api("files/" + slug + "/rename", { path: rows[i].path, name: d.name }),
    ),
  trash: (i) =>
    dialog(
      "Переместить в корзину?",
      note(rows[i].name) + note("Вернуть объект сможет администратор."),
      "В корзину",
      () => api("files/" + slug + "/remove", { path: rows[i].path }),
      "danger",
    ),
  purge: (id) => {
    const t = info.trash.find((t) => t.id === id);
    dialog(
      "Удалить навсегда?",
      note(
        "Объект и все вложенные файлы будут удалены без возможности отмены. Введите «" +
          t.path +
          "» для подтверждения.",
      ) + input("Путь объекта", "path"),
      "Удалить навсегда",
      (d) => api("trash/" + id + "/purge", d),
      "danger",
    );
  },
  undo: (id) =>
    dialog(
      "Вернуть из корзины?",
      note("Текущие файлы сохранятся."),
      "Восстановить",
      () => api("trash/" + id, {}),
    ),
  upload: () =>
    dialog(
      "Загрузить файлы",
      input(
        "До " + bytes(info.limit) + " на файл",
        "files",
        "",
        "type=file required multiple",
      ) +
        note("Существующие файлы не заменяются.") +
        '<small id="progress"></small>',
      "Загрузить",
      async (d, f) => {
        let done = 0,
          errors = [];
        const uploadSlug=slug,uploadPath=path,selected=Array.from(f.elements.files.files),progress=f.querySelector("#progress");
        for (const file of selected) {
          if(!f.isConnected)break;
          progress.textContent = "Загрузка · " + file.name;
          try {
            await api(
              "upload/" +
                uploadSlug +
                "?path=" +
                encodeURIComponent(join(uploadPath, file.name)),
              file,
              "PUT",
            );
            done++;
          } catch (e) {
            errors.push(file.name + " · " + e.message);
          }
        }
        if (errors.length) {
          await refresh();
          throw Error("Загружено " + done + ". " + errors.join(", "));
        }
        notify("Загружено файлов · " + done + (done < selected.length ? ". Выбор закрыт; остальные файлы не отправлены." : ""));
      },
    ),
  backup: (id) =>
    dialog(
      "Создать копию",
      choice(
        "Общая папка",
        "slug",
        Object.fromEntries(info.shares.map((s) => [s.slug, s.title])),
        id,
      ) +
        note(
          "В архив войдут все файлы папки. Корзина и учётные записи не копируются.",
        ),
      "Создать копию",
      async (d) => {
        await api("backup/" + d.slug, {});
        view = "backups";
        notify("Задание в очереди");
      },
    ),
  verify: async (id) => {
    await api("copies/" + id + "/verify", {});
    notify("Проверка в очереди");
    await refresh();
  },
  restore: (id) =>
    dialog(
      "Восстановить копию?",
      note(
        "Содержимое появится в новом каталоге исходной папки. Имеющиеся файлы сохранятся.",
      ),
      "Восстановить",
      () => api("copies/" + id + "/restore", {}),
    ),
  user: (id) => {
    const u = info.users.find((u) => u.name === id);
    dialog(
      u ? "Права пользователя" : "Новый пользователь",
      input(
        "Логин",
        "name",
        id,
        u ? "readonly" : "required maxlength=32 placeholder=mango",
      ) +
        input(
          u ? "Новый пароль · необязательно" : "Пароль · от 12 символов",
          "password",
          "",
          (u ? "" : "required ") +
            "type=password minlength=12 maxlength=128 autocomplete=new-password",
        ) +
        check("Активная учётная запись", "enabled", u ? u.enabled : true) +
        info.shares
          .map((s) =>
            choice(
              s.title,
              "s_" + s.slug,
              { "": "Нет доступа", ro: "Чтение", rw: "Чтение и запись" },
              u?.access[s.slug],
            ),
          )
          .join(""),
      "Сохранить",
      async (d) => {
        const access = {};
        for (const s of info.shares)
          if (d["s_" + s.slug]) access[s.slug] = d["s_" + s.slug];
        await api("users", {
          name: d.name,
          password: d.password,
          enabled: !!d.enabled,
          access,
          create: !u,
        });
      },
    );
  },
  copy: async () => {
    await navigator.clipboard.writeText(location.origin + "/dav/");
    notify("Адрес скопирован");
  },
  smart: () => {
    dialog(
      "Отчёт S.M.A.R.T.",
      input(
        "JSON от smartctl · до 4 МиБ",
        "report",
        "",
        "required type=file accept=.json",
      ),
      "Проверить",
    );
    form("#edit", async (d, f) => {
      const file = f.elements.report.files[0];
      if (file.size > 4194304) throw Error("Файл превышает 4 МиБ.");
      let value;
      try {
        value = JSON.parse(await file.text());
      } catch {
        throw Error("Некорректный JSON.");
      }
      $("#smart-report").innerHTML = showSmart(value);
      modal.close();
    });
  },
  renew: keyDialog,
  revoke: () =>
    dialog(
      "Отозвать ключ?",
      note("Клиенты WebDAV потеряют доступ."),
      "Отозвать",
      () => api("key/revoke", {}),
      "danger",
    ),
};
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-act]");
  if (!b || b.disabled) return;
  const { act, id } = b.dataset;
  b.disabled = true;
  try {
    if (["start", "stop", "snapshot"].includes(act)) command(act, id);
    else await actions[act](id);
  } catch (e) {
    notify(e.message);
  } finally {
    b.disabled = false;
  }
});
setInterval(() => {
  if (
    info &&
    !modal.open &&
    !document.hidden &&
    ["backups", "home"].includes(view) &&
    info.jobs?.some((j) => ["running", "queued"].includes(j.state))
  )
    refresh();
}, 2500);
