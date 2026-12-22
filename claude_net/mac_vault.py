"""Protect settings and browser ownership records with a local Keychain key."""
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .mac_native import keychain_item


_NOT_FOUND = -25300  # errSecItemNotFound
_DUPLICATE = -25299  # errSecDuplicateItem
STATE_MAGIC = b"CNM-MAC-1\0"
_PROFILE = b"CNM-MAC-PROFILE-1\0"


def _key(*, create):
    status, key = keychain_item()
    if status == _NOT_FOUND and create:
        key = AESGCM.generate_key(bit_length=256)
        status, _ = keychain_item(key)
        if status == _DUPLICATE:
            # Another instance created the key first. Use only the saved key.
            status, key = keychain_item()
    if status or not key or len(key) != 32:
        raise OSError("无法访问本机钥匙串中的资料密钥，原文件已保留。")
    return key


def _seal(data, encrypt, purpose, *, create=False):
    if not encrypt and len(data) < 12 + 16:
        raise ValueError("本机加密资料不完整。")
    cipher = AESGCM(_key(create=encrypt and create))
    if encrypt:
        nonce = os.urandom(12)
        return nonce + cipher.encrypt(nonce, data, purpose)
    try:
        return cipher.decrypt(data[:12], data[12:], purpose)
    except InvalidTag:
        raise ValueError("本机加密资料校验失败，原文件已保留。") from None


def state_seal(data, encrypt, *, create):
    return _seal(data, encrypt, STATE_MAGIC, create=create)


def profile_seal(data, encrypt):
    # Profiles are created only for previously saved accounts. Never create
    # a replacement key if the original is absent or Keychain denies access.
    return _seal(data, encrypt, _PROFILE)
