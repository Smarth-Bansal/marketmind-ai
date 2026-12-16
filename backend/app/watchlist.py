"""20 NSE large-cap watchlist + Nifty 50 benchmark definitions and entity matching."""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class WatchlistStock:
    ticker: str
    yahoo_symbol: str
    company_name: str
    sector: str
    aliases: tuple[str, ...]


BENCHMARK_TICKER = "NIFTY50"
BENCHMARK_YAHOO_SYMBOL = "^NSEI"

WATCHLIST: tuple[WatchlistStock, ...] = (
    WatchlistStock("RELIANCE", "RELIANCE.NS", "Reliance Industries Limited", "Energy & Telecom", ("reliance industries", "reliance", "ril")),
    WatchlistStock("TCS", "TCS.NS", "Tata Consultancy Services Limited", "IT", ("tata consultancy services", "tcs")),
    WatchlistStock("HDFCBANK", "HDFCBANK.NS", "HDFC Bank Limited", "Banking", ("hdfc bank", "hdfcbank")),
    WatchlistStock("ICICIBANK", "ICICIBANK.NS", "ICICI Bank Limited", "Banking", ("icici bank", "icicibank")),
    WatchlistStock("INFY", "INFY.NS", "Infosys Limited", "IT", ("infosys", "infy")),
    WatchlistStock("BHARTIARTL", "BHARTIARTL.NS", "Bharti Airtel Limited", "Telecom", ("bharti airtel", "airtel", "bhartiartl")),
    WatchlistStock("ITC", "ITC.NS", "ITC Limited", "FMCG", ("itc limited", "itc ltd", "itc")),
    WatchlistStock("SBIN", "SBIN.NS", "State Bank of India", "Banking", ("state bank of india", "sbi", "sbin")),
    WatchlistStock("LT", "LT.NS", "Larsen & Toubro Limited", "Infrastructure", ("larsen & toubro", "larsen and toubro", "l&t")),
    WatchlistStock("HINDUNILVR", "HINDUNILVR.NS", "Hindustan Unilever Limited", "FMCG", ("hindustan unilever", "hul", "hindunilvr")),
    WatchlistStock("BAJFINANCE", "BAJFINANCE.NS", "Bajaj Finance Limited", "Financials / NBFC", ("bajaj finance", "bajfinance")),
    WatchlistStock("AXISBANK", "AXISBANK.NS", "Axis Bank Limited", "Banking", ("axis bank", "axisbank")),
    WatchlistStock("MARUTI", "MARUTI.NS", "Maruti Suzuki India Limited", "Automobile", ("maruti suzuki", "maruti")),
    WatchlistStock("M&M", "M&M.NS", "Mahindra & Mahindra Limited", "Automobile", ("mahindra & mahindra", "mahindra and mahindra", "m&m")),
    WatchlistStock("SUNPHARMA", "SUNPHARMA.NS", "Sun Pharmaceutical Industries Limited", "Pharma", ("sun pharmaceutical", "sun pharma", "sunpharma")),
    WatchlistStock("TITAN", "TITAN.NS", "Titan Company Limited", "Consumer Discretionary", ("titan company", "titan")),
    WatchlistStock("ULTRACEMCO", "ULTRACEMCO.NS", "UltraTech Cement Limited", "Materials", ("ultratech cement", "ultratech", "ultracemco")),
    WatchlistStock("NTPC", "NTPC.NS", "NTPC Limited", "Utilities", ("ntpc limited", "ntpc")),
    WatchlistStock("TATASTEEL", "TATASTEEL.NS", "Tata Steel Limited", "Metals", ("tata steel", "tatasteel")),
    WatchlistStock("WIPRO", "WIPRO.NS", "Wipro Limited", "IT", ("wipro",)),
)

WATCHLIST_BY_TICKER: dict[str, WatchlistStock] = {s.ticker: s for s in WATCHLIST}


def _compile_alias_patterns() -> list[tuple[str, re.Pattern[str]]]:
    patterns: list[tuple[str, re.Pattern[str]]] = []
    # Match longer aliases first to avoid partial collisions (e.g. "hdfc bank" before shorter tokens)
    pairs: list[tuple[str, str]] = []
    for stock in WATCHLIST:
        pairs.append((stock.ticker, stock.company_name.lower()))
        for alias in stock.aliases:
            pairs.append((stock.ticker, alias.lower()))
        pairs.append((stock.ticker, stock.ticker.lower()))
    pairs.sort(key=lambda x: len(x[1]), reverse=True)
    for ticker, alias in pairs:
        escaped = re.escape(alias)
        # Require word boundaries around alphanumeric edges so "itc" doesn't match "pitch"
        pat = re.compile(rf"(?<![a-z0-9]){escaped}(?![a-z0-9])", re.IGNORECASE)
        patterns.append((ticker, pat))
    return patterns


_ALIAS_PATTERNS = _compile_alias_patterns()


def match_watchlist_ticker(text: str) -> str | None:
    """Return the matching watchlist ticker for a headline/company text, or None."""
    if not text:
        return None
    for ticker, pattern in _ALIAS_PATTERNS:
        if pattern.search(text):
            return ticker
    return None
