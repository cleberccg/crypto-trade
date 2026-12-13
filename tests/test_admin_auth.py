from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
import pytest
from webapi import security

def test_explicit_accounts_authenticate():
    for name,role in [('admin','administrator'),('viewer','read-only'),('operator','operator')]:
        assert security.authenticate(name,'Synthetic-only-password-2026!',name)=={'username':name,'role':role}
    assert security.authenticate('admin','wrong','other') is None

@pytest.mark.parametrize('username,role',[('removed','administrator'),('admin','operator')])
def test_unconfigured_identity_or_role_rejected(username,role):
    with pytest.raises(HTTPException): security.create_access_token(username,role)

def test_admin_session_accepted():
    token=security.create_access_token('admin','administrator')
    assert security.get_current_user(HTTPAuthorizationCredentials(scheme='Bearer',credentials=token))['username']=='admin'
