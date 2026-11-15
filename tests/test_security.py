import hashlib
import hmac
import json
import time
import pytest

from nexusflow.config import Settings
from nexusflow.security import (digest_key,issue_key,safe_idempotency_key,
    sign_webhook,verify_webhook,workflow_secret)


def test_issued_token_is_random_and_opaque():
    a,b=issue_key(),issue_key()
    assert a.startswith('nxf_') and b.startswith('nxf_') and a!=b
    assert len(a)>40
    assert digest_key(a)!=a


@pytest.mark.parametrize('value',['','short','a'*5,'a'*121,' spaces ','a\nbbbb','a$;;;;'])
def test_bad_idempotency(value):
    assert not safe_idempotency_key(value)


@pytest.mark.parametrize('value',['run-123456','evt:a12345','request.0001','ABC_123456'])
def test_good_idempotency(value):
    assert safe_idempotency_key(value)


def test_webhook_secret_namespaced():
    master='x'*50
    assert workflow_secret(master,'wf_abc') != workflow_secret(master,'wf_def')
    assert workflow_secret(master,'wf_abc') == workflow_secret(master,'wf_abc')


def test_webhook_roundtrip_and_tamper():
    ts=int(time.time()); body=b'{"budget":5000}'
    secret=workflow_secret('x'*50,'abc')
    signature=sign_webhook(secret,ts,body)
    assert verify_webhook(secret,str(ts),signature,body)
    assert not verify_webhook(secret,str(ts),signature,b'{"budget":5}')
    assert not verify_webhook(secret,str(ts-400),signature,body)
    assert not verify_webhook(secret,str(ts),signature,'invalid'.encode())


@pytest.mark.parametrize(('stamp','sig'),[
    ('soon','a'*64),(None,'a'*64),('123','a'*64),('1234567890','abc'),
    ('1234567890',None),('1234567890','a'*63),('1234567890','z'*64),
    ('1234567890','A'*64)
])
def test_invalid_webhook_headers(stamp,sig):
    assert not verify_webhook('x'*40,stamp,sig,b'{}',now=1234567890)


def test_webhook_time_window():
    sig=sign_webhook('s',1234567890,b'hello')
    assert verify_webhook('s','1234567890',sig,b'hello',window=300,now=1234568189)
    assert not verify_webhook('s','1234567890',sig,b'hello',window=300,now=1234568191)


def test_settings_fail_closed(monkeypatch):
    monkeypatch.delenv('NF_SIGNING_KEY',raising=False)
    with pytest.raises(RuntimeError): Settings.from_env()
    for bad in ['short','REPLACE_WITH_RANDOM_SECRET_64_HEX_CHARACTERS']:
        with pytest.raises(ValueError):Settings('/tmp/no.db',bad).validate()
