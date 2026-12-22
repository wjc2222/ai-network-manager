"""Explicit per-session CONNECT relay for existing Chrome/Edge profiles.

No TLS interception, no destination DNS, no settings writes and no general-purpose
proxy upstream. The browser extension controls routing, never authorization.
"""
import json
import os
import re
import secrets
import select
import socket
import socketserver
import sys
import threading

PORT = 18765
ORIGIN = "chrome-extension://eojokpjgmhccjlhkpehnmignncoaidle"
_CLAUDE = ("claude.ai", "claude.com", "claudeusercontent.com", "claudeassets.com")


def service(host):
    if not re.fullmatch(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]+",host):
        return None
    if host in ("api.anthropic.com","console.anthropic.com","assets-proxy.anthropic.com") or any(
            host==d or host.endswith("."+d) for d in _CLAUDE):
        return "claude"
    if host in ("gemini.google.com","gemini.google","generativelanguage.googleapis.com") or host.endswith(".gemini.google.com"):
        return "gemini"
    return None


def baseline():
    """Mirror only reproducible manual proxy settings. Never export secrets."""
    if sys.platform == "darwin":
        from .mac_proxy import browser_baseline
        return browser_baseline(PORT)
    import winreg
    reject = {"mode":"unsupported"}
    key = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,key) as k:
            def read(name):
                try:return winreg.QueryValueEx(k,name)[0]
                except FileNotFoundError:return ""
            with winreg.OpenKey(k,"Connections") as cfg:
                flags=winreg.QueryValueEx(cfg,"DefaultConnectionSettings")[0][8]
            if flags not in (1,3) or read("AutoConfigURL") or bool(read("ProxyEnable"))!=bool(flags&2):
                return reject
            if flags==1:return {"mode":"system","proxy":"DIRECT","bypass":[]}
            m=re.fullmatch(r"(?:http://)?(?:127\.0\.0\.1|localhost):(\d{1,5})",read("ProxyServer"),re.I)
            if not m or not 1<=int(m[1])<=65535 or int(m[1])==PORT:return reject
            patterns=[x.strip().lower() for x in read("ProxyOverride").split(";") if x.strip()]
            if len(patterns)>128 or any(p!="<local>" and not re.fullmatch(r"[a-z0-9.*-]{1,128}",p) for p in patterns):
                return reject
            return {"mode":"system","proxy":"PROXY 127.0.0.1:"+m[1],"bypass":patterns}
    except (OSError,TypeError,IndexError,AttributeError):
        return reject


def _head(s):
    block=bytearray()
    while b"\r\n\r\n" not in block:
        data=s.recv(4096)
        if not data or len(block)+len(data)>16384:raise ValueError()
        block.extend(data)
    return bytes(block).split(b"\r\n\r\n",1)


def _close(s):
    try:s.shutdown(socket.SHUT_RDWR)
    except OSError:pass
    s.close()


class _Worker(socketserver.BaseRequestHandler):
    def handle(self):
        client=self.request
        server=self.server
        try:
            client.settimeout(8)
            head,tail=_head(client)
            line,*raw=head.decode("latin1").split("\r\n")
            if line.startswith(("GET ","OPTIONS ")):
                server.read_status(client,line,raw)
                return
            m=re.fullmatch(r"CONNECT ([a-zA-Z0-9.-]+):443 HTTP/1\.[01]",line)
            host=m[1].lower().removesuffix(".") if m else ""
            name=service(host)
            if not name:
                client.sendall(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n")
                return
            with server.lock:
                core=server.core
                epoch=server.epoch
                if server.accepted.get(client)!=epoch:return
            if not core or not core.alive():
                client.sendall(b"HTTP/1.1 503 Unavailable\r\nConnection: close\r\n\r\n")
                return
            with socket.create_connection(("127.0.0.1",core.port),timeout=8) as dest:
                with server.lock:
                    if epoch!=server.epoch or server.core is not core:return
                    server.tunnels.update((dest,client))
                try:
                    # Rebuild CONNECT: never forward browser cookies or Proxy-Authorization.
                    dest.sendall(f"CONNECT {host}:443 HTTP/1.1\r\nHost: {host}:443\r\n\r\n".encode("ascii"))
                    response,early=_head(dest)
                    if not re.match(rb"HTTP/1\.[01] 200(?: |\r\n)",response+b"\r\n"):
                        client.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
                        return
                    with server.lock:
                        if epoch!=server.epoch:return
                        server.seen[name]=True
                    client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n"+early)
                    if tail:dest.sendall(tail)
                    while True:
                        ready,_,_=select.select([client,dest],[],[],180)
                        if not ready:return
                        for src in ready:
                            data=src.recv(65536)
                            if not data:return
                            (dest if src is client else client).sendall(data)
                finally:
                    with server.lock:server.tunnels.difference_update((client,dest))
        except (OSError,ValueError,RuntimeError):
            return


class BrowserBridge(socketserver.ThreadingTCPServer):
    daemon_threads=True
    request_queue_size=48
    def __init__(self,port=PORT):
        self.lock=threading.Lock()
        self.capacity=threading.BoundedSemaphore(96)
        self.tunnels=set()
        self.accepted={}
        self.core=None
        self.epoch=""
        self.seen={"claude":False,"gemini":False}
        super().__init__(("127.0.0.1",port),_Worker)
        self.worker=threading.Thread(target=self.serve_forever,args=(.08,),daemon=True)
        self.worker.start()

    def server_bind(self):
        if os.name=="nt":
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()

    def process_request(self,request,client_address):
        if not self.capacity.acquire(blocking=False):
            self.shutdown_request(request)
            return
        with self.lock:self.accepted[request]=self.epoch
        try:super().process_request(request,client_address)
        except BaseException:
            with self.lock:self.accepted.pop(request,None)
            self.capacity.release()
            raise

    def process_request_thread(self,request,client_address):
        try:super().process_request_thread(request,client_address)
        finally:
            with self.lock:self.accepted.pop(request,None)
            self.capacity.release()

    def grant(self,core):
        if not core.alive() or core.port==self.server_address[1]:raise ValueError("专用线路不可用。")
        with self.lock:
            if self.core is not None:raise ValueError("请先断开旧的浏览器线路。")
            self.epoch=secrets.token_hex(12)
            self.core=core
            self.seen={"claude":False,"gemini":False}

    def revoke(self):
        with self.lock:
            self.core=None
            self.epoch=""
            self.seen={"claude":False,"gemini":False}
            for s in self.tunnels.union(self.accepted):_close(s)
            self.tunnels.clear()

    def read_status(self,client,line,headers):
        parts=line.split()
        if len(parts)!=3 or parts[1]!="/status":return
        h={}
        for raw in headers:
            k,sep,v=raw.partition(":")
            if not sep or k.lower() in h:return
            h[k.lower()]=v.strip()
        if h.get("host")!=f"127.0.0.1:{self.server_address[1]}" or h.get("origin",ORIGIN)!=ORIGIN:return
        cors=f"Access-Control-Allow-Origin: {ORIGIN}\r\nAccess-Control-Allow-Headers: X-AI-Manager\r\nAccess-Control-Allow-Methods: GET\r\n"
        if parts[0]=="OPTIONS":
            client.sendall(("HTTP/1.1 204 No Content\r\n"+cors+"Connection: close\r\n\r\n").encode())
            return
        if h.get("x-ai-manager")!="1":return
        with self.lock:
            core,epoch,seen=self.core,self.epoch,self.seen.copy()
        online=bool(core and core.alive())
        with self.lock:
            if self.epoch!=epoch:online=False
        body=json.dumps(dict(version=1,online=online,epoch=epoch if online else "",
                             seen=seen if online else {"claude":False,"gemini":False},baseline=baseline())).encode()
        client.sendall(("HTTP/1.1 200 OK\r\n"+cors+"Content-Type: application/json\r\nCache-Control: no-store\r\n"
                        f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode()+body)

    def close(self):
        self.revoke()
        self.shutdown()
        self.server_close()
        self.worker.join(1)
