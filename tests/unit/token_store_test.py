import time
import responses

from conftest import BASEURL
from gosundpy.gosund import Gosund

def _token(access_token, age_secs=0):
    # A login response, as Tuya sends it and the token store keeps it.
    return {'success': True, 't': int((time.time() - age_secs) * 1000),
            'result': {'access_token': access_token, 'expire_time': 7200,
                'refresh_token': 'refresh', 'uid': 'uid'}}

class _Store(object):
    def __init__(self, token=None):
        self.token = token
    def load(self):
        return self.token
    def save(self, token):
        self.token = token

class _BrokenStore(object):
    def load(self):
        raise Exception('oops')
    def save(self, token):
        raise Exception('oops')

def _gosund(store):
    return Gosund('username', 'password', 'access_id', 'access_key',
            token_store=store)

def _patch_login(access_token):
    responses.add(responses.POST, f'{BASEURL}/users/login',
            json=_token(access_token))

def _logins():
    return [c for c in responses.calls if c.request.url.endswith('/login')]

def _send_command_token_invalid(gosund):
    uri = f'{BASEURL}/devices/device-id/commands'
    responses.add(responses.POST, uri,
            json={'success': False, 'code': 1010, 'msg': 'token invalid'})
    responses.add(responses.POST, uri, json={'success': True})
    gosund.send_commands('device-id', [{'code': 'a', 'value': 1}])

@responses.activate
def test_token_store_uses_saved_token():
    gosund = _gosund(_Store(_token('saved')))
    assert gosund.api.token_info.access_token == 'saved'
    assert _logins() == []

@responses.activate
def test_token_store_saves_login():
    store = _Store()
    _patch_login('new')
    gosund = _gosund(store)
    assert gosund.api.token_info.access_token == 'new'
    assert store.token['result']['access_token'] == 'new'

@responses.activate
def test_token_store_broken_logs_in():
    _patch_login('new')
    gosund = _gosund(_BrokenStore())
    assert gosund.api.token_info.access_token == 'new'

@responses.activate
def test_token_store_token_invalid_uses_newer_saved_token():
    store = _Store(_token('old'))
    gosund = _gosund(store)
    store.token = _token('newer')   # another client logged in and saved it
    _send_command_token_invalid(gosund)
    assert gosund.api.token_info.access_token == 'newer'
    assert _logins() == []

@responses.activate
def test_token_store_token_invalid_logs_in():
    store = _Store(_token('old'))
    gosund = _gosund(store)
    _patch_login('new')
    _send_command_token_invalid(gosund)
    assert gosund.api.token_info.access_token == 'new'
    assert store.token['result']['access_token'] == 'new'
    assert len(_logins()) == 1

@responses.activate
def test_token_store_saves_refreshed_token():
    store = _Store(_token('expired', age_secs=7200))
    gosund = _gosund(store)
    responses.add(responses.POST, f'{BASEURL}/users/token/refresh',
            json=_token('refreshed'))
    responses.add(responses.POST, f'{BASEURL}/devices/device-id/commands',
            json={'success': True})
    gosund.send_commands('device-id', [{'code': 'a', 'value': 1}])
    assert store.token['result']['access_token'] == 'refreshed'
