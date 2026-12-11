import logging

from tuya_iot import TuyaOpenAPI, AuthType, TuyaDeviceManager, TuyaOpenMQ
from tuya_iot.openapi import (TO_C_CUSTOM_REFRESH_TOKEN_API,
        TO_C_CUSTOM_TOKEN_API, TUYA_ERROR_CODE_TOKEN_INVALID)

from .device import GosundDevice
from .exceptions import assert_response_success, GosundException
from .utils import cache_response, wrap_session_timeout

logger = logging.getLogger('gosundpy')

class Gosund(object):

    def __init__(self, username, password, access_id, access_key, country=1,
            endpoint='https://openapi.tuyaus.com', status_cache_seconds=None,
            timeout=None, token_store=None):
        self.api = _TokenStoreOpenAPI(token_store, endpoint, access_id,
                access_key, auth_type=AuthType.CUSTOM)
        if timeout is not None:
            wrap_session_timeout(self.api.session, timeout)

        resp = self.api.connect(username, password, country)
        assert_response_success('connect to api', resp)
        self.manager = TuyaDeviceManager(self.api, TuyaOpenMQ(self.api))
        self._known_devices = {}

        self._status_caching = False
        if status_cache_seconds is not None:
            self.get_device_statuses = cache_response(
                    seconds=status_cache_seconds)(self.get_device_statuses)
            self._status_caching = True

    def get_device(self, device_id):
        resp = self._request(self.manager.get_device_functions, device_id)
        assert_response_success('get device', resp)
        self._add_known_device(device_id)
        return GosundDevice.from_response(resp, device_id, self)

    def get_device_status(self, device_id):
        status = self.get_device_statuses().get(device_id)
        if status is None:
            raise GosundException(
                f'unable to find status for device with id "{device_id}"')
        return status

    def get_device_statuses(self):
        # limit 20 device_ids per api call
        results = []
        known_devices = list(self._known_devices.keys())
        for i in range(0, len(self._known_devices), 20):
            resp = self._request(self.manager.get_device_list_status,
                    known_devices[i:i+20])
            assert_response_success('get device statuses', resp)
            results.extend(resp.get('result') or [])
        return {device['id']: device['status'] for device in results}

    def _request(self, fn, *args):
        # A login with the same account cancels the token of every earlier
        # login. The SDK then logs in again but returns the failed response,
        # so send the request once more.
        resp = fn(*args)
        if resp.get('code') == TUYA_ERROR_CODE_TOKEN_INVALID:
            resp = fn(*args)
        return resp

    def _add_known_device(self, device_id):
        self._known_devices[device_id] = True
        self._clear_statuses_cache()

    def _remove_known_device(self, device_id):
        del self._known_devices[device_id]
        self._clear_statuses_cache()

    def _clear_statuses_cache(self):
        if self._status_caching:
            self.get_device_statuses.clear_cache()

    def send_commands(self, device_id, commands):
        resp = self._request(self.manager.send_commands, device_id, commands)
        codes = [f'{cmd["code"]}:{cmd["value"]}' for cmd in commands]
        assert_response_success(f'send {codes} command to device', resp)
        self._clear_statuses_cache()
        return resp

class _TokenStoreOpenAPI(TuyaOpenAPI):
    # Clients that share a token_store share one token, so that they do not
    # cancel each other's token by logging in. Before a client logs in or
    # refreshes the token, it uses the token in the store if that is not the
    # token it already has. token_store.load() returns the saved login
    # response or None, and token_store.save(response) saves one.

    def __init__(self, token_store, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.token_store = token_store
        self.used_token = None

    def post(self, path, body=None):
        if self.token_store is None or not path.startswith(
                (TO_C_CUSTOM_TOKEN_API, TO_C_CUSTOM_REFRESH_TOKEN_API)):
            return super().post(path, body)
        resp = self._call_store('load')
        if _access_token(resp) in (None, self.used_token):
            resp = super().post(path, body)
            if _access_token(resp):
                self._call_store('save', resp)
        if _access_token(resp):
            self.used_token = _access_token(resp)
        return resp

    def _call_store(self, method, *args):
        # If the store fails, log in as if there were no store.
        try:
            return getattr(self.token_store, method)(*args)
        except Exception as e:
            logger.warning(f'unable to {method} token: '
                    f'[{e.__class__.__name__}] {e}')

def _access_token(resp):
    return ((resp or {}).get('result') or {}).get('access_token')
