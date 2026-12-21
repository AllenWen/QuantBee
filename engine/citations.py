"""一手来源域名规则：白名单之外一律禁止，新闻 / 自媒体 / 股吧 / 卖方研报明确封禁。

历史沿革：该逻辑原在 engine/build_index.py 中，发布程序改为 engine.publish 后
迁到这里，供 records 与 publish 共用。
"""

from __future__ import annotations

from urllib.parse import urlparse

#: 严禁出现在证据引用里的域名（财经新闻 / 股吧 / 雪球 / 自媒体 / 卖方研报与目标价）。
#: 一手来源允许：cninfo.com.cn、sse.com.cn、szse.cn、hkexnews.hk、hkex.com.hk、
#: csrc.gov.cn、公司官网 IR 页面（issuer.ir_hosts）、交易所互动平台等。
BANNED_CITATION_DOMAINS = {
    # 财经新闻 / 门户
    "sina.com.cn", "sina.cn", "eastmoney.com", "wallstreetcn.com", "cls.cn",
    "yicai.com", "caixin.com", "21jingji.com", "stcn.com", "cnstock.com",
    "cs.com.cn", "nbd.com.cn", "hexun.com", "jrj.com.cn", "p5w.net",
    "thepaper.cn", "jiemian.com", "eeo.com.cn", "36kr.com", "huxiu.com",
    "tmtpost.com", "ithome.com", "laohu8.com", "gelonghui.com",
    "bloomberg.com", "reuters.com", "cnbc.com", "ft.com", "wsj.com",
    "marketwatch.com", "seekingalpha.com", "morningstar.com", "yahoo.com",
    "investing.com", "aastocks.com", "etnet.com.hk", "hket.com", "scmp.com",
    "futunn.com", "longbridge.com",
    # 社区 / 股吧 / 雪球 / 自媒体
    "xueqiu.com", "guba.com.cn", "taoguba.com.cn", "tieba.baidu.com",
    "zhihu.com", "weibo.com", "weibo.cn", "toutiao.com", "douyin.com",
    "bilibili.com", "weixin.qq.com", "xiaohongshu.com", "reddit.com",
    "twitter.com", "x.com", "youtube.com", "facebook.com",
    # 卖方研报 / 目标价聚合
    "10jqka.com.cn", "iwencai.com", "hibor.com.cn", "reportify.com",
}


def is_banned_citation_url(url: str) -> bool:
    """URL 是否命中禁用域名（财经新闻 / 股吧 / 雪球 / 自媒体 / 卖方研报）。"""
    host = (urlparse(str(url)).hostname or "").lower().rstrip(".")
    if not host:
        return True
    return any(host == d or host.endswith("." + d) for d in BANNED_CITATION_DOMAINS)
