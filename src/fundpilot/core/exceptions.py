"""应用异常层次。"""


class FundPilotError(Exception):
    """所有可预期的应用异常基类。"""


class ConfigurationError(FundPilotError):
    """配置无效。"""


class DataValidationError(FundPilotError):
    """外部或本地数据不符合约束。"""


class ProviderError(FundPilotError):
    """数据供应商调用失败。"""
