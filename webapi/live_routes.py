"""Authenticated read-only routes mounted by the existing API monitor mode."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder

from webapi.live_monitor import reader
from webapi.schemas import LoginRequest, LoginResponse
from webapi.security import get_current_user, login_response, require_origin

router = APIRouter()


@router.post('/auth/login', response_model=LoginResponse)
def login(payload: LoginRequest, request: Request):
    return login_response(payload, request)


@router.get('/dashboard')
@router.get('/live/overview')
def dashboard(_user=Depends(get_current_user)):
    return jsonable_encoder(reader.snapshot())


@router.get('/live/history')
def history(strategy: str | None = Query(default=None, max_length=100),
            symbol: str | None = Query(default=None, max_length=20),
            timeframe: str | None = Query(default=None, max_length=10),
            since: datetime | None = None, until: datetime | None = None,
            _user=Depends(get_current_user)):
    def utc_naive(value):
        if value is None: return None
        if value.tzinfo is None: raise HTTPException(422, 'Informe período com fuso horário explícito')
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    start, end = utc_naive(since), utc_naive(until)
    if start and end and start > end:
        raise HTTPException(422, 'Período inválido')
    try:
        data = reader._read_db(strategy or None, symbol or None, timeframe or None, start, end)
        return jsonable_encoder({'trades': data['history'], 'orders': data['orders'], 'at': data['at'], 'limit': 200})
    except Exception:
        raise HTTPException(503, 'Histórico MySQL indisponível; detalhes omitidos') from None


@router.get('/live/brl-quote')
def brl_quote(_user=Depends(get_current_user)):
    from webapi.brl_quote import get_brl_quote
    return get_brl_quote()


@router.get('/live/market')
def market(symbol: str = Query(default='BNB/USDT', max_length=20),
           timeframe: str = Query(default='4h', max_length=10), _user=Depends(get_current_user)):
    try:
        return jsonable_encoder(reader.market(symbol, timeframe))
    except ValueError:
        raise HTTPException(422, 'Timeframe não suportado') from None
    except Exception:
        raise HTTPException(503, 'Candles indisponíveis; detalhes omitidos') from None


@router.get('/live/engine')
def engine(symbol: str = Query(default='BNB/USDT', max_length=20),
           timeframe: str = Query(default='4h', max_length=10),
           strategy: str = Query(default='Sma200RegimeGated', max_length=100), _user=Depends(get_current_user)):
    return reader.diagnostics(symbol, timeframe, strategy)


@router.get('/live/services')
def services(_user=Depends(get_current_user)):
    return reader.operational()


from pydantic import BaseModel, StrictBool
from typing import Literal
from fastapi import Request
from webapi.platform_control import controller, PlatformStartError
from webapi.security import require_roles, bearer_scheme


class PlatformStartRequest(BaseModel):
    component: Literal['worker', 'daemon']
    confirm_real_orders: StrictBool = False
    configuration_digest: str


@router.get('/platform/status')
def platform_status(_user=Depends(get_current_user)):
    return controller.status()


@router.post('/platform/start')
def platform_start(payload: PlatformStartRequest, request: Request,
                   _user=Depends(require_roles('operator','administrator')),
                   credentials=Depends(bearer_scheme)):
    require_origin(request.headers.get('origin'))
    def authorize():
        user = get_current_user(credentials)
        if user['role'] not in {'operator', 'administrator'}:
            raise HTTPException(403, 'Insufficient role permissions')
    try:
        return controller.start(payload.component, payload.confirm_real_orders, payload.configuration_digest, authorize=authorize)
    except HTTPException:
        raise
    except PlatformStartError as exc:
        raise HTTPException(409,str(exc)) from None
    except Exception:
        raise HTTPException(503,'Não foi possível iniciar o serviço. Nenhum detalhe sensível foi exibido.') from None
