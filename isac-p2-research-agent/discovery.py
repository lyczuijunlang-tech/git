"""Online literature discovery; credentials are scoped to one HTTP request."""
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
from contextlib import contextmanager
from datetime import datetime, timezone
from urllib.parse import quote, urlencode, urlsplit


class DiscoveryError(ValueError):
    pass


TRUSTED_HOSTS = {"api.crossref.org", "zenodo.org", "raw.githubusercontent.com", "api.deepseek.com", "api.openai.com"}
TRUSTED_HOSTS.update(name.strip().lower() for name in os.environ.get("TRUSTED_API_HOSTS","").split(",") if name.strip())
TUN_RANGE = ipaddress.ip_network("198.18.0.0/15")


@contextmanager
def public_connection(base, timeout):
    u = urlsplit(base.strip().rstrip("/"))
    if (u.scheme != "https" or not u.hostname or u.username is not None
            or u.password is not None or u.query or u.fragment or u.port not in (None, 443)
            or not re.fullmatch(r"(?:/[A-Za-z0-9._~-]+)*/?", u.path)
            or ".." in u.path.split("/")):
        raise DiscoveryError("请输入供应商的 HTTPS API Base URL，仅支持标准 HTTPS 端口。")
    try:
        addrs = socket.getaddrinfo(u.hostname, 443, type=socket.SOCK_STREAM)
        ips = list(dict.fromkeys(ipaddress.ip_address(item[4][0]) for item in addrs))
        allowed = [ip for ip in ips if (ip.is_global and not ip.is_multicast)
                   or (u.hostname in TRUSTED_HOSTS and ip in TUN_RANGE)]
        if not allowed or (u.hostname not in TRUSTED_HOSTS and len(allowed) != len(ips)):
            raise DiscoveryError("请使用公网模型 API 地址。")
        conn = http.client.HTTPSConnection(u.hostname, timeout=timeout, context=ssl.create_default_context())
        # Pin the connection to a validated address while preserving TLS hostname verification.
        try:
            for ip in sorted(allowed, key=lambda address: address.version)[:3]:
                try:
                    with socket.create_connection((str(ip), 443), timeout=min(timeout, 5)) as raw:
                        conn.sock = conn._context.wrap_socket(raw, server_hostname=u.hostname)
                        conn.sock.settimeout(timeout)
                    break
                except OSError:
                    conn.close()
            if conn.sock is None:
                raise DiscoveryError("远端连接失败，请检查 API 地址和网络。")
            yield conn, u.path.rstrip("/")
        finally:
            conn.close()
    except DiscoveryError:
        raise
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise DiscoveryError("远端连接失败或返回格式无效，请检查 API 地址和网络。") from exc


def request_json(base, route, key="", payload=None):
    with public_connection(base, 45 if payload is not None else 12) as (conn, prefix):
        headers = {"Accept": "application/json", "User-Agent": "ISAC-P2-Research/1"}
        if key:
            headers["Authorization"] = "Bearer " + key
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload, ensure_ascii=False).encode()
        conn.request("POST" if data else "GET", prefix + route, body=data, headers=headers)
        res = conn.getresponse()
        if res.status != 200:
            raise DiscoveryError(f"远端返回 HTTP {res.status}。请检查地址、密钥、模型权限或调用限额。")
        body = res.read(4_000_001)
        if len(body) > 4_000_000:
            raise DiscoveryError("响应过大，请缩小检索范围。")
        return json.loads(body)


def zenodo_file_sample(record):
    if not re.fullmatch(r"\d{4,12}", record):
        raise DiscoveryError("Zenodo 记录号无效。")
    base = "https://zenodo.org"
    data = request_json(base, f"/api/records/{record}")
    if data.get("metadata", {}).get("access_right") == "restricted":
        raise DiscoveryError("数据记录要求访问许可。")
    files = [f for f in data.get("files", []) if isinstance(f.get("key"), str)
             and re.search(r"\.(?:mat|csv|h5|hdf5|parquet|npz|npy|zip)$", f["key"], re.I)]
    if not files:
        raise DiscoveryError("公开记录未列出可验证的测量数据文件。")
    measured = [file for file in files if re.search(r"antenna|csi|measurement|channel|sample|pos[0-9]", file["key"], re.I)]
    sample = min(measured or files, key=lambda file: (file.get("size") or 0, file["key"]))
    with public_connection(base, 12) as (conn, _):
        path = f"/records/{record}/files/{quote(sample['key'], safe='')}?download=1"
        conn.request("GET", path, headers={"Range":"bytes=0-511","User-Agent":"ISAC-P2-Research/1"})
        res = conn.getresponse()
        media = res.getheader("Content-Type","").casefold()
        if res.status not in (200,206) or "text/html" in media or not res.read(512):
            raise DiscoveryError(f"数据文件当前未取得，HTTP {res.status}。")
    return {"name":sample["key"],"size":sample.get("size"),"files_listed":len(files),
            "url":base+path, "checked_at":datetime.now(timezone.utc).isoformat()}


def ris_power_file_sample():
    base = "https://raw.githubusercontent.com"
    name = "RIS_RXpower_dataset20.csv"
    path = "/marcantonio14/RIS-Power-Measurements-Dataset/1675a23367d0613bb6b68ba96a5e0d264c3043d7/" + name
    with public_connection(base,12) as (conn,_):
        conn.request("GET",path,headers={"Range":"bytes=0-511","User-Agent":"ISAC-P2-Research/1"})
        response = conn.getresponse()
        if response.status not in (200,206) or not response.read(512):
            raise DiscoveryError(f"数据样本当前无法读取，HTTP {response.status}。")
    return {"name":name,"url":base+path,"checked_at":datetime.now(timezone.utc).isoformat()}


def credentials(p):
    base, key = p.get("base", ""), p.get("key", "")
    if not isinstance(base, str) or not isinstance(key, str) or not base or not key.strip():
        raise DiscoveryError("请填写 API 地址和密钥。")
    if len(key) > 4096 or not re.fullmatch(r"[!-~]+", key.strip()):
        raise DiscoveryError("密钥格式无效。")
    return base, key.strip()


def model_ids(p):
    base, key = credentials(p)
    data = request_json(base, "/models", key)
    ids = [r["id"] for r in data.get("data", []) if isinstance(r, dict) and isinstance(r.get("id"), str)]
    if not ids:
        raise DiscoveryError("服务未返回可用模型，可手动填写模型 ID 后检索。")
    return {"models": list(dict.fromkeys(ids))}


def search_works(queries, years=None):
    works = {}
    errors = []
    for query in queries:
        params = {"query.bibliographic": query, "rows": 10,
                  "select": "DOI,title,author,published,container-title"}
        if years:
            filters = [f"{key}-pub-date:{value:04d}-{suffix}"
                       for key, value, suffix in zip(("from", "until"), years, ("01-01", "12-31"))
                       if value is not None]
            if filters:
                params["filter"] = ",".join(filters)
        try:
            data = request_json("https://api.crossref.org", "/works?" + urlencode(params))
            items = data["message"]["items"]
        except (DiscoveryError, KeyError, TypeError) as exc:
            errors.append(str(exc))
            continue
        for position, item in enumerate(items, 1):
            doi = str(item.get("DOI", "")).lower()
            title = item.get("title") or []
            if not doi.startswith("10.") or not title:
                continue
            row = works.setdefault(doi, {
                "doi": doi, "title": title[0], "authors": ", ".join(
                    " ".join(filter(None, [a.get("given"), a.get("family")])) or a.get("name","")
                    for a in item.get("author", [])[:5]),
                "year": (item.get("published", {}).get("date-parts") or [[None]])[0][0],
                "venue": (item.get("container-title") or [""])[0],
                "url": "https://doi.org/" + quote(doi, safe="/"), "score": 0,
            })
            row["score"] += 1 / (60 + position)
    if len(errors) == len(queries):
        raise DiscoveryError("Crossref 检索失败，请稍后重试。")
    return {"papers": sorted(works.values(), key=lambda r: -r["score"])[:12],
            "partial": bool(errors), "queries": queries}


