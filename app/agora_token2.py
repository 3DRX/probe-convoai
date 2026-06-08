from __future__ import annotations

import base64
import hmac
import random
import struct
import time
import zlib
from collections import OrderedDict
from hashlib import sha256

TOKEN_VERSION = "007"
ROLE_PUBLISHER = 1


def build_rtc_token_v2(
    *,
    app_id: str,
    app_certificate: str,
    channel: str,
    uid: int,
    expire_seconds: int,
) -> str:
    token = AccessToken(app_id=app_id, app_certificate=app_certificate, expire=expire_seconds)
    rtc_service = ServiceRtc(channel_name=channel, uid=uid)
    rtc_service.add_privilege(ServiceRtc.PRIVILEGE_JOIN_CHANNEL, expire_seconds)
    rtc_service.add_privilege(ServiceRtc.PRIVILEGE_PUBLISH_AUDIO_STREAM, expire_seconds)
    rtc_service.add_privilege(ServiceRtc.PRIVILEGE_PUBLISH_VIDEO_STREAM, expire_seconds)
    rtc_service.add_privilege(ServiceRtc.PRIVILEGE_PUBLISH_DATA_STREAM, expire_seconds)
    token.add_service(rtc_service)
    return token.build()


class Service:
    def __init__(self, service_type: int) -> None:
        self._service_type = service_type
        self._privileges: dict[int, int] = {}

    def service_type(self) -> int:
        return self._service_type

    def add_privilege(self, privilege: int, expire: int) -> None:
        self._privileges[privilege] = expire

    def pack(self) -> bytes:
        privileges = OrderedDict(sorted(self._privileges.items(), key=lambda item: item[0]))
        return pack_uint16(self._service_type) + pack_map_uint32(privileges)


class ServiceRtc(Service):
    SERVICE_TYPE = 1
    PRIVILEGE_JOIN_CHANNEL = 1
    PRIVILEGE_PUBLISH_AUDIO_STREAM = 2
    PRIVILEGE_PUBLISH_VIDEO_STREAM = 3
    PRIVILEGE_PUBLISH_DATA_STREAM = 4

    def __init__(self, channel_name: str, uid: int) -> None:
        super().__init__(ServiceRtc.SERVICE_TYPE)
        self._channel_name = channel_name.encode("utf-8")
        self._uid = b"" if uid == 0 else str(uid).encode("utf-8")

    def pack(self) -> bytes:
        return super().pack() + pack_string(self._channel_name) + pack_string(self._uid)


class AccessToken:
    def __init__(
        self,
        *,
        app_id: str,
        app_certificate: str,
        issue_ts: int = 0,
        expire: int = 900,
    ) -> None:
        random.seed(time.time())
        self._app_id = app_id
        self._app_certificate = app_certificate
        self._issue_ts = issue_ts if issue_ts else int(time.time())
        self._expire = expire
        self._salt = random.randint(1, 99_999_999)
        self._services: dict[int, Service] = {}

    def add_service(self, service: Service) -> None:
        self._services[service.service_type()] = service

    def build(self) -> str:
        self._validate()

        app_id = self._app_id.encode("utf-8")
        app_certificate = self._app_certificate.encode("utf-8")
        signing = hmac.new(pack_uint32(self._issue_ts), app_certificate, sha256).digest()
        signing = hmac.new(pack_uint32(self._salt), signing, sha256).digest()

        signing_info = (
            pack_string(app_id)
            + pack_uint32(self._issue_ts)
            + pack_uint32(self._expire)
            + pack_uint32(self._salt)
            + pack_uint16(len(self._services))
        )
        for service_type in sorted(self._services):
            signing_info += self._services[service_type].pack()

        signature = hmac.new(signing, signing_info, sha256).digest()
        return TOKEN_VERSION + base64.b64encode(
            zlib.compress(pack_string(signature) + signing_info)
        ).decode("utf-8")

    def _validate(self) -> None:
        if not _is_uuid(self._app_id):
            raise ValueError("AGORA_APP_ID must be a 32-character hex string")
        if not _is_uuid(self._app_certificate):
            raise ValueError("AGORA_APP_CERTIFICATE must be a 32-character hex string")
        if not self._services:
            raise ValueError("at least one token service is required")


def _is_uuid(value: str) -> bool:
    if len(value) != 32:
        return False
    try:
        bytearray.fromhex(value)
    except ValueError:
        return False
    return True


def pack_uint16(value: int) -> bytes:
    return struct.pack("<H", int(value))


def pack_uint32(value: int) -> bytes:
    return struct.pack("<I", int(value))


def pack_string(value: bytes) -> bytes:
    return pack_uint16(len(value)) + value


def pack_map_uint32(value: OrderedDict[int, int]) -> bytes:
    return pack_uint16(len(value)) + b"".join(
        pack_uint16(key) + pack_uint32(item)
        for key, item in value.items()
    )
