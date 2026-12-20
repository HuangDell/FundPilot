"""生成本机原生日频服务，不自行操作系统服务管理器。"""

import re
from pathlib import Path

from fundpilot.scheduler.config import DailyConfig


def quote(value: str | Path, *, command: bool = False) -> str:
    """转义 systemd 字符串、说明符及命令中的环境变量展开。"""
    text = str(value)
    if any(character in text for character in "\n\r\x00"):
        raise ValueError("systemd values must not contain control line separators")
    text = text.replace("%", "%%").replace("\\", "\\\\").replace('"', '\\"')
    if command:
        text = text.replace("$", "$$")
    return f'"{text}"'


def render_units(
    config: DailyConfig, config_path: Path, project: Path, user: str
) -> dict[str, str]:
    """返回系统级 service 和 timer，路径来自配置，业务仍以普通用户运行。"""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", user):
        raise ValueError("invalid systemd service user")
    if not project.is_absolute() or not config_path.is_absolute():
        raise ValueError("project and configuration paths must be absolute")
    root = config.storage_root
    log = config.data_dir / "logs" / "paper-systemd.log"
    directory = str(project).replace("%", "%%")
    command = (
        f"{quote(project / '.venv/bin/python', command=True)} -m fundpilot.scheduler "
        f"--config {quote(config_path, command=True)}"
    )
    service = f"""[Unit]
Description=FundPilot single-account daily paper pipeline
Wants=network-online.target
After=network-online.target time-sync.target
RequiresMountsFor={quote(root)} {quote(project)}
StartLimitIntervalSec=3600
StartLimitBurst=3

[Service]
Type=oneshot
User={user}
WorkingDirectory={directory}
UMask=0077
Environment={quote("TMPDIR=" + str(root / "tmp"))}
Environment={quote("XDG_CACHE_HOME=" + str(root / "cache"))}
Environment={quote("MPLCONFIGDIR=" + str(root / "cache" / "matplotlib"))}
Environment=OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
UnsetEnvironment=http_proxy https_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY all_proxy
ExecStartPre=/usr/bin/mountpoint -q {quote(root, command=True)}
ExecStart={command}
TimeoutStartSec=15min
Restart=on-failure
RestartSec=5min
RestartPreventExitStatus=75
MemoryMax=1G
MemorySwapMax=0
CPUQuota=100%
TasksMax=64
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths={quote(config.data_dir)} {quote(root / "cache")} {quote(root / "tmp")}
StandardOutput=append:{log}
StandardError=append:{log}
"""
    timer = f"""[Unit]
Description=FundPilot daily paper schedule (Asia/Shanghai)

[Timer]
OnCalendar={config.on_calendar}
Persistent=true
AccuracySec=1min
Unit=fundpilot-daily.service

[Install]
WantedBy=timers.target
"""
    return {"fundpilot-daily.service": service, "fundpilot-daily.timer": timer}
