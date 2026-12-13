from __future__ import annotations
import ipaddress
import os
import uvicorn

def bind_host(host=None):
    host = host or os.getenv('API_BIND_HOST','127.0.0.1')
    try:
        local = ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = host == 'localhost'
    if not local and os.getenv('API_ALLOW_EXTERNAL_BIND','0') != '1':
        raise RuntimeError('External bind requires API_ALLOW_EXTERNAL_BIND=1 and a TLS reverse proxy')
    return host

if __name__ == '__main__':
    uvicorn.run('webapi.app:app', host=bind_host(), port=int(os.getenv('API_PORT','8000')),
                proxy_headers=False, access_log=False)
