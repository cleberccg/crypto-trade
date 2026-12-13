"""Compatibility imports; implementation lives in pinned ccg-market-quality 0.1.0.
Local audited wheel is used until authenticated publication is available.
"""
from ccg_market_quality import (
    TIMEFRAME_DELTA,
    QualityReport,
    check_aggregation,
    check_candles,
    dataset_hash,
    drop_exact_duplicates,
)

__all__ = [
    'TIMEFRAME_DELTA', 'QualityReport', 'check_aggregation', 'check_candles',
    'dataset_hash', 'drop_exact_duplicates',
]
