#!/usr/bin/env python3
"""Frappe MCP server for Codex: build apps and work with records on one Frappe site. Standard library only.

Config (never part of the plugin): ~/.config/frappe-codex/config.json, or FRAPPE_PLUGIN_CONFIG=<path>
    {"url": "https://frappe.example.com", "api_key": "...", "api_secret": "..."}
Frappe decides what this key may do. The key is sent only to that URL; redirects are not followed.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

VERSION = "0.1.0"
DEFAULT_CONFIG = "~/.config/frappe-codex/config.json"
MAX_TEXT = 60000
LAYOUT = {"Section Break", "Column Break", "Tab Break", "HTML", "Button", "Heading", "Fold"}


class Failure(Exception):
	pass


# ---- Frappe over HTTP ----

class _NoRedirect(urllib.request.HTTPRedirectHandler):
	def redirect_request(self, *a, **k):
		return None


def config():
	path = os.path.expanduser(os.environ.get("FRAPPE_PLUGIN_CONFIG") or DEFAULT_CONFIG)
	try:
		with open(path, encoding="utf-8") as f:
			doc = json.load(f)
	except (OSError, ValueError):
		raise Failure(f"读不到 Frappe 配置文件 {path}（要有 url、api_key、api_secret）") from None
	url = str(doc.get("url") or "").rstrip("/")
	parts = urllib.parse.urlsplit(url)
	host = parts.hostname or ""
	local = host in ("127.0.0.1", "localhost", "::1") or host.endswith(".localhost")
	if not host or parts.username or parts.path or not (parts.scheme == "https" or (parts.scheme == "http" and local)):
		raise Failure("配置里的 url 要是 https 的站点根地址（本机测试可以用 http）")
	if not doc.get("api_key") or not doc.get("api_secret"):
		raise Failure("配置文件里缺 api_key 或 api_secret")
	return url, f"token {doc['api_key']}:{doc['api_secret']}"


def server_message(raw):
	try:
		doc = json.loads(raw)
	except ValueError:
		return ""
	if not isinstance(doc, dict):
		return ""
	out = []
	try:
		for item in json.loads(doc.get("_server_messages") or "[]"):
			try:
				out.append(json.loads(item).get("message", ""))
			except (ValueError, AttributeError):
				out.append(str(item))
	except ValueError:
		pass
	return "；".join(x for x in out if x) or str(doc.get("exception") or doc.get("exc_type") or doc.get("message") or "")


def http(method, path, query=None, body=None):
	url, auth = config()
	if query:
		path += "?" + urllib.parse.urlencode({k: v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
		                                      for k, v in query.items() if v is not None})
	headers = {"Authorization": auth, "Accept": "application/json"}
	data = None
	if body is not None:
		data = json.dumps(body, ensure_ascii=False).encode("utf-8")
		headers["Content-Type"] = "application/json"
	req = urllib.request.Request(url + path, data=data, method=method, headers=headers)
	try:
		with urllib.request.build_opener(_NoRedirect).open(req, timeout=110) as r:
			raw = r.read()
	except urllib.error.HTTPError as e:
		if e.code in (301, 302, 303, 307, 308):
			raise Failure(f"站点要跳转到别处（{e.code}），为了不把钥匙带过去，这里不跟") from None
		msg = server_message(e.read())
		raise Failure(f"Frappe 答复 {e.code}：{msg}" if msg else f"Frappe 答复 {e.code}") from None
	except urllib.error.URLError as e:
		raise Failure(f"连不上 Frappe（{url}）：{e.reason}") from None
	try:
		return json.loads(raw) if raw else {}
	except ValueError:
		raise Failure("Frappe 回的不是 JSON") from None


def seg(text):
	return urllib.parse.quote(str(text), safe="")


def resource(doctype, name=None):
	return "/api/resource/" + seg(doctype) + ("" if name is None else "/" + seg(name))


def get_doc(doctype, name):
	return http("GET", resource(doctype, name)).get("data")


def desk_url(doctype=None, name=None):
	url, _ = config()
	if not doctype:
		return url + "/desk"
	slug = seg(doctype.strip().lower().replace(" ", "-").replace("_", "-"))
	return url + "/desk/" + slug + ("" if not name else "/" + seg(name))


# ---- tools ----

def t_status(a):
	user = http("GET", "/api/method/frappe.auth.get_logged_user").get("message")
	roles = [r.get("role") for r in (get_doc("User", user) or {}).get("roles", [])]
	url, _ = config()
	return {"site": url, "user": user, "roles": roles}


def t_list_doctypes(a):
	filters = []
	if a.get("custom_only", True):
		filters.append(["custom", "=", 1])
	if a.get("search"):
		filters.append(["name", "like", f"%{a['search']}%"])
	if a.get("module"):
		filters.append(["module", "=", a["module"]])
	return http("GET", resource("DocType"), {"filters": filters, "fields": ["name", "module", "custom", "istable", "issingle"],
	                                         "limit_page_length": int(a.get("limit") or 100), "order_by": "name asc"}).get("data")


def _field_view(f):
	keep = ("fieldname", "fieldtype", "label", "options", "reqd", "unique", "default", "read_only", "in_list_view",
	        "depends_on", "fetch_from", "description")
	return {k: f[k] for k in keep if f.get(k) not in (None, "", 0)}


def t_describe(a):
	d = get_doc("DocType", a["doctype"])
	return {"name": d["name"], "module": d.get("module"), "custom": d.get("custom"), "istable": d.get("istable"),
	        "autoname": d.get("autoname"), "title_field": d.get("title_field"),
	        "fields": [_field_view(f) for f in d.get("fields", [])],
	        "permissions": [{k: v for k, v in p.items() if k in ("role", "read", "write", "create", "delete", "submit",
	                                                              "if_owner", "permlevel") and v} for p in d.get("permissions", [])],
	        "url": desk_url(d["name"])}


def _check_fields(fields):
	if not isinstance(fields, list) or not all(isinstance(f, dict) for f in fields):
		raise Failure("fields 要是一组对象")
	for f in fields:
		if f.get("fieldtype") not in LAYOUT and not f.get("fieldname"):
			raise Failure(f"字段缺 fieldname：{json.dumps(f, ensure_ascii=False)}")


def _exists(doctype, name):
	return bool(http("GET", resource(doctype), {"filters": [["name", "=", name]], "limit_page_length": 1}).get("data"))


def t_save_doctype(a):
	name, fields = a["name"].strip(), a.get("fields") or []
	_check_fields(fields)
	extra = {k: a[k] for k in ("istable", "issingle", "autoname", "title_field", "is_submittable", "permissions",
	                           "naming_rule", "track_changes") if k in a}
	if not _exists("DocType", name):
		if not fields:
			raise Failure("新建 DocType 要给 fields")
		doc = {"name": name, "module": a.get("module") or "Custom", "custom": 1, "fields": fields, "track_changes": 1, **extra}
		if not doc.get("istable") and "permissions" not in doc:
			doc["permissions"] = [{"role": "System Manager", "read": 1, "write": 1, "create": 1, "delete": 1}]
		made = http("POST", resource("DocType"), body=doc).get("data")
		return {"created": made["name"], "fields": len(made.get("fields", [])), "url": desk_url(made["name"])}
	cur = get_doc("DocType", name)
	if not cur.get("custom"):
		raise Failure(f"{name} 是系统自带或应用代码里的类型，这里只改自定义的（要给它加字段用 Custom Field）")
	merged = list(cur.get("fields", []))
	by_name = {f.get("fieldname"): i for i, f in enumerate(merged)}
	added, changed = [], []
	for f in fields:
		i = by_name.get(f.get("fieldname"))
		if i is None:
			after = f.pop("insert_after", None)
			pos = by_name.get(after)
			merged.insert(len(merged) if pos is None else pos + 1, f)
			by_name = {x.get("fieldname"): n for n, x in enumerate(merged)}
			added.append(f.get("fieldname") or f.get("fieldtype"))
		else:
			merged[i] = {**merged[i], **f}
			changed.append(f["fieldname"])
	drop = set(a.get("remove_fields") or [])
	missing = drop - {f.get("fieldname") for f in merged}
	if missing:
		raise Failure("要删的字段不存在：" + "、".join(sorted(missing)))
	merged = [f for f in merged if f.get("fieldname") not in drop]
	for n, f in enumerate(merged, 1):
		f["idx"] = n
	body = {"fields": merged, **extra, "modified": cur.get("modified")}
	http("PUT", resource("DocType", name), body=body)
	return {"updated": name, "added": added, "changed": changed, "removed": sorted(drop), "url": desk_url(name)}


def t_list(a):
	return http("GET", resource(a["doctype"]), {
		"filters": a.get("filters"), "fields": a.get("fields") or ["*"], "order_by": a.get("order_by"),
		"limit_page_length": min(int(a.get("limit") or 20), 500), "limit_start": int(a.get("start") or 0),
		"parent": a.get("parent")}).get("data")


def t_get(a):
	return get_doc(a["doctype"], a["name"])


def t_create(a):
	doc = http("POST", resource(a["doctype"]), body=a["values"]).get("data")
	return {"name": doc.get("name"), "url": desk_url(a["doctype"], doc.get("name")), "doc": doc}


def t_update(a):
	return http("PUT", resource(a["doctype"], a["name"]), body=a["values"]).get("data")


def t_delete(a):
	http("DELETE", resource(a["doctype"], a["name"]))
	return {"deleted": a["name"], "doctype": a["doctype"]}


def t_call(a):
	method = a["method"].strip()
	if not all(c.isalnum() or c in "._" for c in method):
		raise Failure("method 要是点号路径，比如 frappe.client.get_count")
	args = a.get("args") or {}
	if str(a.get("http_method") or "POST").upper() == "GET":
		return http("GET", "/api/method/" + method, args).get("message")
	return http("POST", "/api/method/" + method, body=args).get("message")


def t_link(a):
	return {"url": desk_url(a.get("doctype"), a.get("name"))}


def _obj(props, required=()):
	return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}


S = {"type": "string"}
I = {"type": "integer"}
B = {"type": "boolean"}
O = {"type": "object"}
A = {"type": "array"}
AO = {"type": "array", "items": {"type": "object"}}
READ = {"readOnlyHint": True, "openWorldHint": False}
WRITE = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}
DESTROY = {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False}

TOOLS = {
	"frappe_status": (t_status, "看连的是哪个 Frappe 站点、用的什么账号和角色", _obj({}), READ),
	"frappe_list_doctypes": (t_list_doctypes, "列出 DocType（表）。默认只列自定义的；custom_only=false 看全部",
	                         _obj({"search": S, "module": S, "custom_only": B, "limit": I}), READ),
	"frappe_describe": (t_describe, "看一张表的字段、命名和权限", _obj({"doctype": S}, ["doctype"]), READ),
	"frappe_save_doctype": (t_save_doctype, "新建自定义 DocType，或给已有的自定义 DocType 加字段、改字段、删字段（remove_fields 会让该列的数据看不到）",
	                        _obj({"name": S, "module": S, "fields": AO, "remove_fields": {"type": "array", "items": S},
	                              "istable": I, "issingle": I, "autoname": S, "naming_rule": S, "title_field": S,
	                              "is_submittable": I, "track_changes": I, "permissions": AO}, ["name"]), DESTROY),
	"frappe_list": (t_list, "按条件查记录。filters 形如 [[\"status\",\"=\",\"Open\"]]；查子表要给 parent",
	                _obj({"doctype": S, "filters": A, "fields": {"type": "array", "items": S}, "order_by": S,
	                      "limit": I, "start": I, "parent": S}, ["doctype"]), READ),
	"frappe_get": (t_get, "读一条记录（含子表）", _obj({"doctype": S, "name": S}, ["doctype", "name"]), READ),
	"frappe_create": (t_create, "新建一条记录。子表字段给一组对象", _obj({"doctype": S, "values": O}, ["doctype", "values"]), WRITE),
	"frappe_update": (t_update, "改一条记录的若干字段（子表给了就整表替换）",
	                  _obj({"doctype": S, "name": S, "values": O}, ["doctype", "name", "values"]), DESTROY),
	"frappe_delete": (t_delete, "删除一条记录（删 DocType 会连数据一起删）。删之前要用户同意",
	                  _obj({"doctype": S, "name": S}, ["doctype", "name"]), DESTROY),
	"frappe_call": (t_call, "调用 Frappe 的白名单接口，如 frappe.model.workflow.apply_workflow、frappe.client.get_count",
	                _obj({"method": S, "args": O, "http_method": {"type": "string", "enum": ["GET", "POST"]}}, ["method"]), DESTROY),
	"frappe_link": (t_link, "给用户一个在浏览器里打开某张表或某条记录的链接", _obj({"doctype": S, "name": S}), READ),
}


# ---- MCP over stdio ----

def reply(mid, result=None, error=None):
	msg = {"jsonrpc": "2.0", "id": mid}
	if error is not None:
		msg["error"] = error
	else:
		msg["result"] = result
	sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
	sys.stdout.flush()


def call_tool(name, args):
	entry = TOOLS.get(name)
	if not entry:
		return {"content": [{"type": "text", "text": f"没有这个工具：{name}"}], "isError": True}
	fn, _, schema, _ = entry
	try:
		missing = [k for k in schema["required"] if args.get(k) in (None, "")]
		if missing:
			raise Failure("缺参数：" + "、".join(missing))
		text = json.dumps(fn(args), ensure_ascii=False, indent=1, default=str)
		if len(text) > MAX_TEXT:
			text = text[:MAX_TEXT] + "\n…（太长，已截断：用 fields、filters、limit 缩小范围）"
		return {"content": [{"type": "text", "text": text}], "isError": False}
	except Failure as e:
		return {"content": [{"type": "text", "text": str(e)}], "isError": True}
	except (KeyError, TypeError, ValueError, AttributeError) as e:
		return {"content": [{"type": "text", "text": f"参数或回包不对：{type(e).__name__}: {e}"}], "isError": True}


def handle(msg):
	mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
	if mid is None:
		return
	if method == "initialize":
		reply(mid, {"protocolVersion": params.get("protocolVersion") or "2025-06-18", "capabilities": {"tools": {}},
		            "serverInfo": {"name": "frappe", "version": VERSION}})
	elif method == "ping":
		reply(mid, {})
	elif method == "tools/list":
		reply(mid, {"tools": [{"name": n, "description": d, "inputSchema": s, "annotations": ann}
		                      for n, (_, d, s, ann) in TOOLS.items()]})
	elif method == "tools/call":
		reply(mid, call_tool(params.get("name"), params.get("arguments") or {}))
	else:
		reply(mid, error={"code": -32601, "message": f"method not found: {method}"})


def main():
	for line in sys.stdin:
		line = line.strip()
		if not line:
			continue
		try:
			msg = json.loads(line)
		except ValueError:
			reply(None, error={"code": -32700, "message": "parse error"})
			continue
		if isinstance(msg, dict):
			handle(msg)


if __name__ == "__main__":
	main()
