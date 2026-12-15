# -*- coding: utf-8 -*-
"""网络工具（P2）：web_fetch 抓正文 / web_search 搜索（DDG 兜底 + 可配置 API Key）。"""
import html
import ipaddress
import json
import re
import socket
import urllib.parse
from typing import Any, Dict, List

import requests
from bs4 import BeautifulSoup

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AI-GZT/2.0"}


def _cfg() -> Dict[str, Any]:
    try:
        import sys, os
        base = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
        d = json.load(open(os.path.join(base, "config.json"), encoding="utf-8"))
        return d.get("web_search") or {}
    except Exception:
        return {}


def _is_private_host(host: str) -> bool:
    try:
        for res in socket.getaddrinfo(host, None):
            ip = ipaddress.ip_address(res[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local:
                return True
    except Exception:
        return False
    return False


def web_fetch(url: str, max_chars: int = 12000) -> str:
    u = str(url or "").strip()
    if not u.startswith(("http://", "https://")):
        return "❌ 只支持 http/https URL"
    try:
        host = urllib.parse.urlparse(u).hostname or ""
        if host and _is_private_host(host):
            return "❌ 拒绝访问本地/内网地址（web_fetch 只允许公网）"
        ds_base, ds_key = _deepseek_key()
        if ds_key:
            try:
                return _ds_fetch(u, ds_base, ds_key)[:max_chars]
            except Exception as e:
                print(f"[web_fetch] DeepSeek 抓取失败，回退直连: {e}")
        r = requests.get(u, headers=UA, timeout=20)
        r.raise_for_status()
        ctype = r.headers.get("content-type", "")
        if "html" not in ctype and "text" not in ctype:
            return f"❌ 不支持的内容类型: {ctype}"
        soup = BeautifulSoup(r.text, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        title = (soup.title.string if soup.title else "") or ""
        text = soup.get_text("\n")
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        body = f"标题：{title.strip()}\nURL：{u}\n\n{text}"
        if len(body) > max_chars:
            body = body[:max_chars] + f"\n…（已截断，共 {len(text)} 字符）"
        return body
    except Exception as e:
        return f"❌ 抓取失败: {e}"


def _bing(query: str, count: int) -> List[dict]:
    r = requests.get("https://www.bing.com/search", params={"q": query, "count": count},
                     headers={**UA, "Accept-Language": "zh-CN,zh;q=0.9"}, timeout=20)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    out = []
    for item in soup.select("li.b_algo"):
        a = item.select_one("h2 a")
        if not a:
            continue
        sn = item.select_one(".b_caption p, .b_lineclamp2, .b_lineclamp3, .b_lineclamp4")
        out.append({"title": a.get_text(" ", strip=True), "url": a.get("href", ""),
                    "snippet": sn.get_text(" ", strip=True)[:200] if sn else ""})
        if len(out) >= count:
            break
    return out


def _deepseek_key() -> tuple:
    """返回 (base, key)：priority: web_search 配置 → 使用 api.deepseek.com 的模型槽位。"""
    cfg = _cfg()
    key = str(cfg.get("api_key") or "")
    base = str(cfg.get("base_url") or "https://api.deepseek.com").rstrip("/")
    if key:
        return base, key
    try:
        import os, sys, json as _j
        b = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
        d = _j.load(open(os.path.join(b, "models_config.json"), encoding="utf-8"))
        for m in d.get("models", []):
            u = str(m.get("api_url") or "")
            k = str(m.get("api_key") or "")
            if "api.deepseek.com" in u and k.startswith("sk-"):
                base = u.split("/v1")[0].rstrip("/") or base
                return base, k
    except Exception:
        pass
    return base, ""


def _ds_search(query: str, count: int, base: str, key: str) -> List[dict]:
    r = requests.post(base + "/v1/tools/search",
                      headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                      json={"query": query, "count": count}, timeout=30)
    r.raise_for_status()
    out = []
    for x in (r.json().get("results") or [])[:count]:
        out.append({"title": x.get("title", ""), "url": x.get("url", ""),
                    "snippet": str(x.get("summary") or x.get("snippet") or "")[:300]})
    return out


def _ds_fetch(url: str, base: str, key: str) -> str:
    r = requests.post(base + "/v1/tools/fetch",
                      headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                      json={"url": url}, timeout=40)
    r.raise_for_status()
    d = r.json()
    return f"标题：{d.get('title', '')}\nURL：{url}\n\n{d.get('content', '')}"


def _baidu(query: str, count: int) -> List[dict]:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Cookie": "BAIDUID=ABCDEF1234567890ABCDEF1234567890:FG=1; BIDUPSID=ABCDEF1234567890; PSTM=1717200000; BD_UPN=12314753; H_PS_PSSID=40245_40080_39669_40481_40448_40324_39936_40434_40284_40385_26350; BDORZ=B490B5EBF6F3CD402E515D22BCDA1598;",
    }
    r = requests.get("https://www.baidu.com/s",
                     params={"wd": query, "rn": count, "ie": "utf-8", "tn": "baidu"},
                     headers=headers, timeout=20)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    items = soup.select("div.result.c-container") or soup.select("div.c-container") or soup.select("div.result")
    out = []
    for item in items:
        a = item.select_one("h3 a")
        if not a:
            continue
        href = a.get("href", "")
        if not href:
            continue
        sn = item.select_one("span.content-right_8Zs40, div.c-abstract, p.c-line-clamp1")
        out.append({"title": a.get_text(" ", strip=True), "url": href,
                    "snippet": sn.get_text(" ", strip=True)[:200] if sn else ""})
        if len(out) >= count:
            break
    return out


def _ddg(query: str, count: int) -> List[dict]:
    r = requests.post("https://html.duckduckgo.com/html/", data={"q": query},
                      headers=UA, timeout=20)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    out = []
    for res in soup.select(".result"):
        a = res.select_one(".result__a")
        if not a:
            continue
        href = a.get("href", "")
        if "uddg=" in href:
            try:
                href = urllib.parse.unquote(re.search(r"uddg=([^&]+)", href).group(1))
            except Exception:
                pass
        sn = res.select_one(".result__snippet")
        out.append({"title": a.get_text(" ", strip=True),
                    "url": href,
                    "snippet": sn.get_text(" ", strip=True) if sn else ""})
        if len(out) >= count:
            break
    return out


def _brave(query: str, count: int, key: str) -> List[dict]:
    r = requests.get("https://api.search.brave.com/res/v1/web/search",
                     params={"q": query, "count": count},
                     headers={**UA, "Accept": "application/json",
                              "X-Subscription-Token": key}, timeout=20)
    r.raise_for_status()
    out = []
    for x in (r.json().get("web", {}) or {}).get("results", [])[:count]:
        out.append({"title": x.get("title", ""), "url": x.get("url", ""),
                    "snippet": x.get("description", "")})
    return out


def _tavily(query: str, count: int, key: str) -> List[dict]:
    r = requests.post("https://api.tavily.com/search",
                      json={"api_key": key, "query": query, "max_results": count},
                      headers=UA, timeout=30)
    r.raise_for_status()
    data = r.json()
    return [{"title": x.get("title", ""), "url": x.get("url", ""),
             "snippet": x.get("content", "")} for x in data.get("results", [])[:count]]


def web_search(query: str, count: int = 5) -> str:
    q = str(query or "").strip()
    if not q:
        return "❌ 缺少 query"
    cfg = _cfg()
    provider = str(cfg.get("provider") or "auto").lower()
    key = str(cfg.get("api_key") or "")
    count = max(1, min(10, int(count or cfg.get("max_results") or 5)))
    errs = []
    order = []
    ds_base, ds_key = _deepseek_key()
    if provider in ("deepseek", "auto") and ds_key:
        order.append(("deepseek", lambda: _ds_search(q, count, ds_base, ds_key)))
    if provider == "brave" and key:
        order.append(("brave", lambda: _brave(q, count, key)))
    elif provider == "tavily" and key:
        order.append(("tavily", lambda: _tavily(q, count, key)))
    elif provider == "ddg":
        order.append(("ddg", lambda: _ddg(q, count)))
    elif provider == "deepseek":
        pass
    else:
        # auto：Bing（当前可用）→ 百度 → DDG
        order.append(("bing", lambda: _bing(q, count)))
        order.append(("baidu", lambda: _baidu(q, count)))
        order.append(("ddg", lambda: _ddg(q, count)))
    res = []
    used = ""
    for name, fn in order:
        try:
            res = fn()
            if res:
                used = name
                break
        except Exception as e:
            errs.append(f"{name}: {e}")
    if not res:
        return f"❌ 搜索失败（{' ; '.join(errs) or '无结果'}）"
    provider = used or provider
    if not res:
        return f"⚠️ 未搜索到结果（provider={provider}）"
    lines = [f"搜索「{q}」，来源 {provider}，共 {len(res)} 条："]
    for i, x in enumerate(res, 1):
        lines.append(f"\n{i}. {x['title']}\n{x['url']}\n{x['snippet'][:200]}")
    return "\n".join(lines)


def dispatch(name: str, params: Dict[str, Any]) -> str:
    p = params or {}
    if name == "web_fetch":
        return web_fetch(str(p.get("url") or ""), int(p.get("max_chars") or 12000))
    if name == "web_search":
        return web_search(str(p.get("query") or ""), int(p.get("count") or 5))
    return f"❌ 未知网络工具: {name}"
