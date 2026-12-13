"""Safe JSON normalization and SQL helpers."""
import json,math
from datetime import date,datetime
from decimal import Decimal
from sqlalchemy import text

def clean(value):
    if isinstance(value,dict): return {str(k):clean(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)): return [clean(v) for v in value]
    if isinstance(value,float): return value if math.isfinite(value) else None
    if isinstance(value,Decimal): return str(value)
    if isinstance(value,(date,datetime)): return value.isoformat()
    if hasattr(value,'item'): return clean(value.item())
    return value

def dumps(value): return json.dumps(clean(value),ensure_ascii=False,allow_nan=False)
def rows(engine,query,params=None):
    with engine.connect() as c: return [dict(r) for r in c.execute(text(query),params or {}).mappings()]
def audit(engine,user,action,detail):
    with engine.begin() as c: c.execute(text('INSERT INTO research.audit(user_id,action,detail) VALUES (:user,:action,CAST(:detail AS jsonb))'),{'user':user,'action':action,'detail':dumps(detail)})
