"""Offline provisioning: never imports project settings or displays secrets."""
import argparse
import getpass
import json
import os
from pathlib import Path
import re
import secrets
from argon2 import PasswordHasher, Type

def provision(directory,username,role,password):
    if not directory.is_absolute() or not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{0,99}',username):
        raise ValueError('Absolute directory and canonical username required')
    if len(password)<16 or password.lower() in {'admin','password','changeme','change-me','viewer','operator'}:
        raise ValueError('Use a unique password of at least 16 characters')
    if role not in {'read-only','operator','administrator'}:
        raise ValueError('Invalid role')
    directory.mkdir(parents=True,exist_ok=True)
    auth = directory/'users.json'
    data = json.loads(auth.read_text(encoding='utf-8')) if auth.exists() else {'session_epoch':secrets.token_hex(16),'users':{}}
    old = data['users'].get(username,{})
    data['users'][username] = {'role':role,'enabled':True,'session_version':old.get('session_version',0)+1,
        'password_hash':PasswordHasher(time_cost=3,memory_cost=65536,parallelism=4,type=Type.ID).hash(password)}
    temporary = directory/'users.new'
    with open(os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w',encoding='utf-8') as stream:
        json.dump(data,stream,indent=2)
    temporary.replace(auth)
    key = directory/'jwt.key'
    if not key.exists():
        with open(os.open(key,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w',encoding='ascii') as stream:
            stream.write(secrets.token_hex(32))
    return auth

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory',required=True,type=Path)
    parser.add_argument('--username',required=True)
    parser.add_argument('--role',required=True,choices=['read-only','operator','administrator'])
    args=parser.parse_args()
    password=getpass.getpass('New password (16+ characters): ')
    if password != getpass.getpass('Confirm password: '):
        parser.error('Passwords do not match')
    try: provision(args.directory,args.username,args.role,password)
    except (ValueError,OSError): parser.error('Provisioning failed; details omitted')
    print('Provisioned. Restrict directory ACLs before deployment; no API or worker was started.')
