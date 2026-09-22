"""Shared market-price vocabulary patterns (#253 → #302 PR-D1).

The #253 injection pipeline scrubs whitelisted free text against a
market-price vocabulary (decision-time information must never leak
into research prompts). The #302 ``domain_insight`` lesson type
reuses the SAME vocabulary for its ``judgement.statement``
fail-closed check — one wordlist, two consumers, so a vocabulary
bump fixes both sides at once (#302 设计稿 §5).

Behavior is byte-identical to the patterns that lived in
``trader/lessons/injection.py`` before extraction; that module now
imports from here.
"""
from __future__ import annotations

import re

#: Regex over whitelisted free text: decision-time market-price
#: vocabulary. Case-insensitive, word-ish boundaries.
#: English vocabulary: case-insensitive, word boundaries
#: (``\bprice\b`` etc. — bare ``price``/``prices``/``quote``/
#: ``mid`` are decision-time market words too, #253 PR
#: review; ``\bmid\b`` keeps "midfield"/"middle" intact).
#:
#: #302 PR-D2 review (P1-1): the old pattern put ``\b`` BEFORE the
#: alternation group, so derived forms whose prefix is another
#: English word — ``underpriced`` / ``overpriced`` / ``undervalued``
#: / ``overvalued`` / ``mispriced`` … — never matched (no word
#: boundary inside "under|priced"). A statement like "the draw was
#: underpriced all week" therefore passed the fail-closed check.
#: These alternatives anchor the boundary AFTER the optional
#: (under|over|mis) prefix so every derived form is caught; the
#: prefix is REQUIRED for ``-valued`` (bare "valued" is ordinary
#: football vocabulary), optional-free for ``pric-`` (bare
#: price forms were already blocked).
MARKET_PRICE_CONTENT_PATTERN: re.Pattern[str] = re.compile(
    r"(?i)(?:"
    r"\b(?:under|over|mis)[ _-]?pric(?:es?|ed|ing)\b|"
    r"\b(?:under|over|mis)[ _-]?valu(?:es?|ed|ing)\b|"
    r"\b(?:q[ _-]?mid|qmid|midpoint|best[ _-]?bid|best[ _-]?ask|"
    r"pric(?:es?|ed|ing)|quot(?:es?|ed|ing)|bids?|asks?|spread|"
    r"book(?:ie|ies|maker|makers)?|order[ _-]?book|"
    r"implied[ _-]?prob(?:ability)?\b|market[ _-]?(?:price|prob|quote)|"
    r"mids?|"
    r"odds|decimal[ _-]?odds|favourite|favorite)\b"
    r")"
)

#: 中文价格词：``\b`` 对 CJK 无效（``\w`` 含 CJK 字符，词边界永不触
#: 发），必须用子串匹配（#253 PR review: 裸中文价格词一律拦）。
#: #302 PR-D2 review (P1-1) 中文侧：被低估/被高估（以及紧跟赔率类
#: 名词的低估/高估）携带与 underpriced/overpriced 相同的价格语义
#: ——「平局被低估」即价格语言，fail-closed 拦截；裸「低估/高估」
#: 语境过宽（「主队实力被看低」是纯足球叙述），仅在显式赔率类
#: 名词邻接时拦截。
MARKET_PRICE_CONTENT_ZH_PATTERN: re.Pattern[str] = re.compile(
    r"赔率|赔\s*率|盘口|盤口|亚盘|价格|价\s*格|水位|水\s*位|水价|均价|市价|报价|欧赔"
    r"|被低估|被高估|(?:低估|高估)了?\s*(?:的\s*)?(?:赔率|盘口|水位|价格|水价)"
    r"|(?:赔率|盘口|水位|价格|水价)\s*被?\s*(?:低估|高估)"
)


def statement_is_market_blind(statement: str) -> bool:
    """True when the free text carries no market-price vocabulary."""
    text = statement or ""
    if MARKET_PRICE_CONTENT_ZH_PATTERN.search(text):
        return False
    return MARKET_PRICE_CONTENT_PATTERN.search(text) is None
