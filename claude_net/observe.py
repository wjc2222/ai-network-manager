"""Passive socket-table sampling. Does not intercept traffic or establish protection."""
from collections import Counter
import ipaddress
import socket

import psutil


STATUS_LABELS = {
    "public_peer":"发现专用代理以外的公网连接",
    "unverified":"当前样本未能完整核实连接",
    "proxy_observed":"已观察到专用代理连接",
}
LABELS = {
    "proxy":"已建立到专用代理的 TCP 连接",
    "public_tcp":"其他公网 TCP 连接或尝试",
    "public_udp":"有公网对端的 UDP 套接字",
    "local_other":"其他回环、局域网或非公网对端，路径未验证",
    "proxy_pending":"专用代理 TCP 尚未建立或已在关闭",
    "udp_unverified":"UDP 无已知对端，路径未验证",
    "unreadable":"无法确认套接字状态",
    "access_denied":"无法读取部分进程的连接",
    "changed":"采样期间进程已退出或成员改变",
    "no_samples":"当前没有可用的连接样本",
    "job_unavailable":"无法读取此窗口的作业成员",
}


def _members(get_job_pids):
    # Get JobObjectBasicProcessIdList from the handle owner. Never infer by EXE name,
    # parent-process ancestry, or machine-wide filtering of similarly named processes.
    members=set(get_job_pids())
    if any(type(n) is not int or n<=0 for n in members):
        raise ValueError
    return members


def _result(rows):
    if not rows:
        rows[("no_samples",None,None)]=1
    categories={key[0] for key in rows}
    status=("public_peer" if categories & {"public_tcp","public_udp"} else
            "proxy_observed" if categories=={"proxy"} else "unverified")
    return {"status":status,"rows":[{"category":category,"ip_version":version,
                                     "port":port,"count":count}
            for (category,version,port),count in sorted(rows.items(),
                key=lambda r:(r[0][0],r[0][1] or 0,r[0][2] or 0))]}


def _classify(conn, proxy_port):
    version={socket.AF_INET:4,socket.AF_INET6:6}.get(conn.family)
    if version is None or conn.type not in (socket.SOCK_STREAM,socket.SOCK_DGRAM):
        return ("unreadable",None,None)
    if not conn.raddr:
        # A listening TCP socket does not constitute a peer sample.
        return ("udp_unverified",version,None) if conn.type==socket.SOCK_DGRAM else None
    try:
        ip=ipaddress.ip_address(conn.raddr[0].split("%",1)[0])
        port=conn.raddr[1]
        if type(port) is not int or not 0<port<=65535 or version!=ip.version:
            raise ValueError
    except (AttributeError,IndexError,ValueError,TypeError):
        return ("unreadable",version,None)
    # Keep the socket family's IP version in aggregate results even for mapped v4.
    target=getattr(ip,"ipv4_mapped",None) or ip
    if conn.type==socket.SOCK_STREAM and version==4 and str(target)=="127.0.0.1" and port==proxy_port:
        return ("proxy" if conn.status==psutil.CONN_ESTABLISHED else "proxy_pending",version,port)
    if target.is_global and not target.is_multicast:
        return ("public_tcp" if conn.type==socket.SOCK_STREAM else "public_udp",version,port)
    return ("local_other",version,port)


def sample(job_pids, proxy_port):
    """Take one privacy-preserving sample of a job specified by its live membership callback.

    Returns status and aggregated rows. An inaccessible member cannot convert other
    successful observations into a clean result. A public peer always raises a warning.
    Never returns peer IPs, domains, PIDs, paths, packet content or exception messages.
    """
    if not callable(job_pids) or type(proxy_port) is not int or not 1<=proxy_port<=65535:
        raise ValueError("需要受管进程组和有效的专用代理端口。")
    result=Counter()
    try:
        before=_members(job_pids)
    except Exception:
        result[("job_unavailable",None,None)]+=1
        return _result(result)
    collected={}
    for pid in before:
        rows=Counter()
        try:
            proc=psutil.Process(pid)
            for connection in proc.net_connections(kind="inet"):
                k=_classify(connection,proxy_port)
                if k: rows[k]+=1
            if not proc.is_running():
                rows=Counter({("changed",None,None):1})
        except psutil.AccessDenied:
            rows=Counter({("access_denied",None,None):1})
        except psutil.NoSuchProcess:
            rows=Counter({("changed",None,None):1})
        except (OSError,psutil.Error,ValueError):
            rows=Counter({("unreadable",None,None):1})
        collected[pid]=rows
    try:
        after=_members(job_pids)
    except Exception:
        return _result(Counter({("job_unavailable",None,None):1}))
    for pid in before & after:
        result.update(collected[pid])
    if before!=after:
        result[("changed",None,None)]+=len(before ^ after)
    return _result(result)
