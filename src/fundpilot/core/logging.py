"""应用日志配置。"""

import logging


def configure_logging(level: str = "INFO") -> None:
    """配置统一的标准输出日志。"""
    logging.basicConfig(level=getattr(logging, level.upper(), logging.INFO), format="%(asctime)s %(levelname)s %(name)s %(message)s")
