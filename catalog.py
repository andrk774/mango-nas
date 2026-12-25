"""The only images and bindings accepted by the host service."""

APPS = {
    "tools": dict(
        name="IT-Tools",
        description="Конвертеры, генераторы и редакторы",
        image="corentinth/it-tools@sha256:8b8128748339583ca951af03dfe02a9a4d7363f61a216226fc28030731a5a61f",
        port=18451,
        inside=80,
        volume=None,
    ),
    "uptime": dict(
        name="Uptime Kuma",
        description="Мониторинг сайтов и сервисов",
        image="louislam/uptime-kuma@sha256:d4cc60d8f4f2b103425ae4206ddbb2f2cc8f01b3280c7b9f9b4f1a5dc9eb279e",
        port=18452,
        inside=3001,
        volume="/app/data",
    ),
    "pdf": dict(
        name="Stirling PDF",
        description="Сборка, сжатие и разделение PDF",
        image="stirlingtools/stirling-pdf@sha256:140fb187a1a4d6b3fc2d10713c24c52eced6f0898743ce277a77d14ca57d8667",
        port=18453,
        inside=8080,
        volume="/configs",
    ),
    "metrics": dict(
        name="Beszel",
        description="Центр мониторинга серверов",
        image="henrygd/beszel@sha256:b0be90bd4aee2993fde763032a5098ce4386fba43cfe5031ec017b8d9e8c97a2",
        port=18454,
        inside=8090,
        volume="/beszel_data",
    ),
    "workspace": dict(
        name="Mango AI Workspace",
        description="Редактор рабочих копий, история версий и локальный анализ кода",
        image="mango-ai-workspace:0.1.0",
        local=True,
        port=18455,
        inside=8460,
        volume="/state",
    ),
}
TRANSITIONS = {"missing": "install", "running": "stop", "stopped": "start"}
