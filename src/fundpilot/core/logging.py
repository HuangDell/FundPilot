"""应用日志配置。"""

import logging

DEFAULT_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def configure_logging(level: str = "INFO") -> None:
    """配置统一的标准输出日志。"""
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not root.handlers:
        logging.basicConfig(level=root.level, format=DEFAULT_FORMAT)


def get_logger(name: str) -> logging.Logger:
    """返回项目模块使用的命名日志记录器。"""
    return logging.getLogger(f"fundpilot.{name}")
