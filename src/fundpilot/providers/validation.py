"""Phase 0 公开接口探测，供应商依赖延迟导入。"""


def fetch_sample(name: str):  # type: ignore[no-untyped-def]
    """获取单个验证样本，网络调用由脚本进程超时控制。"""
    import akshare as ak  # type: ignore[import-untyped]

    calls = {
        "fund_list": lambda: ak.fund_name_em(),
        "fund_info": lambda: ak.fund_individual_basic_info_xq(symbol="110020"),
        "nav": lambda: ak.fund_open_fund_info_em(symbol="110020", indicator="单位净值走势"),
        "cumulative_nav": lambda: ak.fund_open_fund_info_em(
            symbol="110020", indicator="累计净值走势"
        ),
        "dividends": lambda: ak.fund_open_fund_info_em(symbol="110020", indicator="分红送配详情"),
        "status": lambda: ak.fund_purchase_em(),
        "fees": lambda: ak.fund_fee_em(symbol="110020", indicator="申购费率"),
        "index": lambda: ak.index_zh_daily_sina(symbol="sh000300"),
        "index_secondary": lambda: ak.index_zh_daily_tx(symbol="sh000300"),
        "minutes": lambda: ak.index_zh_hist_min_em(symbol="000300", period="5"),
        "calendar": lambda: ak.calendar_trade_date_hist_sina(),
    }
    return calls[name]()
