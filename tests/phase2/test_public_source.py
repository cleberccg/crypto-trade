"""Fixed public-only HTTP adapter; all responses are mock transports."""
import httpx,pytest
from research_platform.public_data import public_json
from research_platform.lake_maintenance import RateLimited,IntegrityError

def test_public_source_preserves_exact_raw_bytes():
    raw=b' [ [1, "2"] ] '
    with httpx.Client(base_url='https://data-api.binance.vision',transport=httpx.MockTransport(lambda request:httpx.Response(200,content=raw))) as client:
        result=public_json(client,'/api/v3/klines',{'symbol':'TESTUSDT'})
    assert result.raw_bytes==raw and result.data==[[1,'2']]

@pytest.mark.parametrize('headers',[{'Authorization':'synthetic'},{'X-MBX-APIKEY':'synthetic'}])
def test_public_source_rejects_credentials_before_request(headers):
    with httpx.Client(base_url='https://data-api.binance.vision',headers=headers,transport=httpx.MockTransport(lambda _:pytest.fail('Must not make request'))) as client:
        with pytest.raises(ValueError):public_json(client,'/api/v3/klines')

@pytest.mark.parametrize('path',['/api/v3/order','/sapi/v1/account','https://untrusted.example/api/v3/klines'])
def test_public_source_rejects_non_market_paths(path):
    with httpx.Client(base_url='https://data-api.binance.vision',transport=httpx.MockTransport(lambda _:pytest.fail('Must not request forbidden paths'))) as client:
        with pytest.raises(ValueError):public_json(client,path)

def test_public_source_bounds_body_and_halts_on_rate_limit():
    for status,error,payload in [(429,RateLimited,b'{}'),(200,IntegrityError,b' '*((8*1024**2)+1))]:
        with httpx.Client(base_url='https://data-api.binance.vision',transport=httpx.MockTransport(lambda _,status=status,payload=payload:httpx.Response(status,content=payload))) as client:
            with pytest.raises(error):public_json(client,'/api/v3/klines')
