"""生成独立的飞书常驻服务，与日频任务分离。"""

import re
from pathlib import Path

from fundpilot.notifications.config import FeishuConfig
from fundpilot.scheduler.systemd import quote


def render_service(config: FeishuConfig, config_path: Path, project: Path, user: str) -> str:
    """普通用户运行，只允许 SSD 数据、缓存和临时目录写入。"""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", user):
        raise ValueError("invalid service user")
    if not project.is_absolute() or not config_path.is_absolute():
        raise ValueError("absolute paths required")
    root = config.storage_root
    command = (
        f"{quote(project / '.venv/bin/python', command=True)} -m fundpilot.notifications "
        f"--config {quote(config_path, command=True)}"
    )
    return f"""[Unit]
Description=FundPilot Feishu bot (long connection)
Wants=network-online.target
After=network-online.target time-sync.target
RequiresMountsFor={quote(root)} {quote(project)}
StartLimitIntervalSec=600
StartLimitBurst=10

[Service]
Type=simple
User={user}
WorkingDirectory={str(project).replace("%", "%%")}
UMask=0077
Environment={quote("TMPDIR=" + str(root / "tmp"))}
Environment={quote("XDG_CACHE_HOME=" + str(root / "cache"))}
Environment=PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
UnsetEnvironment=http_proxy https_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY all_proxy
ExecStartPre=/usr/bin/mountpoint -q {quote(root, command=True)}
ExecStart={command}
Restart=on-failure
RestartSec=30
TimeoutStopSec=25
MemoryMax=512M
MemorySwapMax=0
CPUQuota=100%
TasksMax=32
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths={quote(config.data_dir)} {quote(root / "cache")} {quote(root / "tmp")}
StandardOutput=null
StandardError=null

[Install]
WantedBy=multi-user.target
"""
