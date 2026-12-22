"""Small, in-process bindings for macOS system proxy settings and Keychain items."""
from contextlib import ExitStack
import ctypes as ct
import plistlib


def _bind(framework, name, result, *args):
    fn = getattr(framework, name)
    fn.restype = result
    fn.argtypes = args
    return fn


_ptr = ct.c_void_p
_ref = ct.POINTER(_ptr)
_cf = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
_sec = ct.CDLL("/System/Library/Frameworks/Security.framework/Security")
_net = ct.CDLL("/System/Library/Frameworks/CFNetwork.framework/CFNetwork")
_release = _bind(_cf, "CFRelease", None, _ptr)
_data = _bind(_cf, "CFDataCreate", _ptr, _ptr, ct.c_char_p, ct.c_long)
_data_len = _bind(_cf, "CFDataGetLength", ct.c_long, _ptr)
_data_ptr = _bind(_cf, "CFDataGetBytePtr", _ptr, _ptr)
_string = _bind(_cf, "CFStringCreateWithCString", _ptr, _ptr, ct.c_char_p, ct.c_uint32)
_dictionary = _bind(_cf, "CFDictionaryCreateMutable", _ptr, _ptr, ct.c_long, _ptr, _ptr)
_set = _bind(_cf, "CFDictionarySetValue", None, _ptr, _ptr, _ptr)
_copy = _bind(_sec, "SecItemCopyMatching", ct.c_int32, _ptr, _ref)
_add = _bind(_sec, "SecItemAdd", ct.c_int32, _ptr, _ref)
_proxies = _bind(_net, "CFNetworkCopySystemProxySettings", _ptr)
_plist = _bind(_cf, "CFPropertyListCreateData", _ptr, _ptr, _ptr, ct.c_long, ct.c_ulong, _ref)


def _owned(stack, value):
    if not value:
        raise OSError("macOS 无法返回所需数据。")
    stack.callback(_release, value)
    return value


def _bytes(data, limit):
    length = _data_len(data)
    if not 0 < length <= limit:
        raise OSError("macOS 返回的数据长度异常。")
    return ct.string_at(_data_ptr(data), length)


def keychain_item(value=None):
    """Read or create the app's generic password. Never update an existing item."""
    with ExitStack() as stack:
        query = _owned(stack, _dictionary(
            None, 0, ct.byref(_ptr.in_dll(_cf, "kCFTypeDictionaryKeyCallBacks")),
            ct.byref(_ptr.in_dll(_cf, "kCFTypeDictionaryValueCallBacks"))))

        def put(key, obj):
            _set(query, _ptr.in_dll(_sec, key), obj)

        put("kSecClass", _ptr.in_dll(_sec, "kSecClassGenericPassword"))
        # kCFStringEncodingUTF8
        put("kSecAttrService", _owned(stack, _string(None, b"io.github.wjc2222.ai-network-manager", 0x08000100)))
        put("kSecAttrAccount", _owned(stack, _string(None, b"vault-v1", 0x08000100)))
        if value is not None:
            put("kSecValueData", _owned(stack, _data(None, value, len(value))))
            return _add(query, None), None
        put("kSecReturnData", _ptr.in_dll(_cf, "kCFBooleanTrue"))
        result = _ptr()
        status = _copy(query, ct.byref(result))
        if status:
            return status, None
        return status, _bytes(_owned(stack, result), 32)


def proxy_settings():
    """Read the system dictionary directly, without evaluating PAC or using environment proxies."""
    with ExitStack() as stack:
        settings = _owned(stack, _proxies())
        # kCFPropertyListBinaryFormat_v1_0
        data = _owned(stack, _plist(None, settings, 200, 0, None))
        result = plistlib.loads(_bytes(data, 1024 * 1024))
        if not isinstance(result, dict):
            raise OSError("无法读取系统代理设置。")
        return result
