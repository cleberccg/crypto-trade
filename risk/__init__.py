"""Lazy risk exports keep pure filter/simulation imports free of operational settings."""
from importlib import import_module
__all__=['PositionSizer','RiskManager','TradeRiskParams']
def __getattr__(name):
    if name not in __all__: raise AttributeError(name)
    module=import_module('risk.position_sizer' if name=='PositionSizer' else 'risk.risk_manager')
    value=getattr(module,name)
    globals()[name]=value
    return value
