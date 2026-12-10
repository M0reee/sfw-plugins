#!/usr/bin/env python3
"""SFW-builder from inside SFW: the person signed in to this SFW desktop works in a Frappe app as themselves.

Identity comes from the desktop's local slip socket (company/ontology_slip.py): one slip, five minutes, one use,
signed by the SFW company. There is no Frappe password anywhere. Actions run as the person's AI account, whose
key is fetched fresh for each command and never printed.

    sfwb.py whoami
    sfwb.py open [/desk/path]          one-time login link for the right panel (use it within five minutes)
    sfwb.py actions <app>
    sfwb.py run <app> <action> [json]  runs as your AI account, by the app's tiers
    sfwb.py query <doctype> [json filters]
    sfwb.py sheets <app>               the printable forms an app has
    sfwb.py sheet <app> <sheet> <record> <folder>   saves that record's form as an Excel file in the folder
    sfwb.py contact <person_id> <about> [reason]   ask that person's 小秘 for help
    sfwb.py log
    sfwb.py spec <app> <folder>        saves the spec an existing app is built from as <folder>/<app>.json, to change it
    sfwb.py check <spec.json> | plan <spec.json> | apply <spec.json>   building: anyone in the company; an existing app only by its builder or the owner

Which site this skill talks to is pinned in config.json next to SKILL.md ({"frappe_url", "aud"}); SFWB_FRAPPE_URL /
SFWB_AUD override it. The aud is never taken from the site itself: a slip asked for the wrong aud could be replayed
at that other Core.

frappe_url may be the SFW-builder directory (builder.haixing.pro): every company has its own site there. The skill
reads the company id out of its slip, asks the directory for that company's site (opened on first use, about a
minute) and remembers the answer in ~/.sfw/sfw-builder-sites.json. The directory only checks the slip, so the same
slip then logs in at the company site.

Output is one JSON document on stdout. Exit 1 on an error, with {"ok": false, "error": ...}.
"""
import http.client
import http.cookiejar
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

SOURCE = "SFW 对话"
CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "config.json")


class Failure(Exception):
	pass


def _config():
	try:
		with open(CONFIG, encoding="utf-8") as f:
			doc = json.load(f)
	except (OSError, ValueError):
		doc = {}
	url = (os.environ.get("SFWB_FRAPPE_URL") or doc.get("frappe_url") or "").rstrip("/")
	aud = os.environ.get("SFWB_AUD") or doc.get("aud") or ""
	if not url or not aud:
		raise Failure("这个技能还没配好：config.json 里要有 frappe_url 和 aud（装技能时写）")
	if not _url_ok(url):
		raise Failure(f"frappe_url 只能是 https，或本机的 http：{url}")
	return url, aud


def _loopback(host):
	return host in ("127.0.0.1", "localhost", "::1") or (host or "").endswith(".localhost")


def _url_ok(url, under=None):
	"""https（本机测试可以 http）、不带账号和路径；给了 under 时还得是它的子域名（目录站指去的公司站点）。"""
	parts = urllib.parse.urlsplit(url)
	if parts.scheme != "https" and not (parts.scheme == "http" and _loopback(parts.hostname)):
		return False
	if parts.username or parts.path not in ("", "/") or parts.query or parts.fragment:
		return False
	if under is not None:
		root = urllib.parse.urlsplit(under).hostname or ""
		if not (parts.hostname or "").endswith("." + root):
			return False
	return True


def socket_path():
	if os.environ.get("SFWB_SLIP_SOCKET"):
		return os.environ["SFWB_SLIP_SOCKET"]
	state_db = os.environ.get("SFW_STATE_DB")
	if state_db:
		base = os.path.dirname(os.path.abspath(os.path.expanduser(state_db)))
	else:
		base = os.path.abspath(os.path.expanduser(os.environ.get("SFW_HOME") or "~/.sfw"))
		profile = re.sub(r"[^A-Za-z0-9_-]", "", os.environ.get("SFW_PROFILE", ""))[:32]  # profile_lock.profile_name
		if profile:
			base = os.path.join(base, "profiles", profile)
	return os.path.join(base, "run", "ontology-slip.sock")


class _UnixConnection(http.client.HTTPConnection):
	def __init__(self, path):
		super().__init__("localhost", timeout=20)
		self.path = path

	def connect(self):
		self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
		self.sock.settimeout(20)
		self.sock.connect(self.path)


def slip():
	path = socket_path()
	if not os.path.exists(path):
		raise Failure(f"找不到 SFW 的身份通道（{path}）。请在已登录公司账号的 SFW 里使用。")
	conn = _UnixConnection(path)
	body = json.dumps({"aud": AUD, "client": "sfw-builder"})
	conn.request("POST", "/v1/slip", body=body, headers={"Content-Type": "application/json"})
	resp = conn.getresponse()
	doc = json.loads(resp.read() or b"{}")
	if resp.status != 200 or not doc.get("ok"):
		raise Failure(f"SFW 没有签发身份凭条：{doc.get('error') or resp.status}")
	return doc["slip"]


SITES_CACHE = os.path.join(os.path.expanduser(os.environ.get("SFW_HOME") or "~/.sfw"), "sfw-builder-sites.json")


def _claims(slip_text):
	"""The slip's payload, read without checking the signature: only used to pick which site to go to."""
	import base64
	try:
		seg = slip_text.split(".")[1]
		return json.loads(base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4)))
	except (IndexError, ValueError):
		raise Failure("SFW 给的身份凭条看不懂") from None


def _cache(update=None):
	try:
		with open(SITES_CACHE, encoding="utf-8") as f:
			doc = json.load(f)
	except (OSError, ValueError):
		doc = {}
	if update:
		doc.update(update)
		os.makedirs(os.path.dirname(SITES_CACHE), exist_ok=True)
		tmp = SITES_CACHE + ".tmp"
		with open(tmp, "w", encoding="utf-8") as f:
			json.dump(doc, f)
		os.replace(tmp, SITES_CACHE)
	return doc


def _directory_call(path, body=None):
	req = urllib.request.Request(DIRECTORY + path, data=urllib.parse.urlencode(body).encode() if body else None,
	                             method="POST" if body else "GET", headers={"Accept": "application/json"})
	try:
		with urllib.request.urlopen(req, timeout=30) as r:
			return json.loads(r.read() or b"{}").get("message") or {}
	except urllib.error.HTTPError as e:
		if e.code == 404:
			return None
		raise Failure(_server_message(e.read()) or f"目录站答复 {e.code}") from None
	except urllib.error.URLError as e:
		raise Failure(f"连不上 SFW-builder（{DIRECTORY}）：{e.reason}") from None


def site_slip():
	"""(这家公司的站点地址, 一张还没用过的凭条)。第一次用时目录站开站，最多等 3 分钟。"""
	global FRAPPE
	text = slip()
	tenant = str(_claims(text).get("tenant_id") or "")
	cached = _cache().get(tenant)
	if cached and _url_ok(cached, under=DIRECTORY):
		FRAPPE = cached
		return cached, text
	view = _directory_call("/api/method/sfw_components.tenancy.enter", {"slip": text})
	if view is None or view.get("status") == "here":   # 不是目录站：frappe_url 就是公司自己的站点（单站点装法）
		return FRAPPE, text
	waited = 0
	while view.get("status") == "preparing" and waited < 180:
		time.sleep(5)
		waited += 5
		view = _directory_call("/api/method/sfw_components.tenancy.status?" + urllib.parse.urlencode({"tenant_id": tenant}))
	if view.get("status") != "ready":
		raise Failure(view.get("error") or "你公司的 SFW-builder 站点还在准备，过一两分钟再试")
	if not _url_ok(view.get("site_url") or "", under=DIRECTORY):
		raise Failure(f"目录站给的站点地址不对：{view.get('site_url')}")
	_cache({tenant: view["site_url"].rstrip("/")})
	FRAPPE = view["site_url"].rstrip("/")
	if waited:               # 等过了：凭条可能已过期，换一张新的去登录
		text = slip()
	return FRAPPE, text


def _frappe_json(method, path, body=None, opener=None, headers=None):
	data = urllib.parse.urlencode(body).encode() if body is not None else None
	req = urllib.request.Request(FRAPPE + path, data=data, method=method,
	                             headers={"Accept": "application/json", **(headers or {}),
	                                      **({"Content-Type": "application/x-www-form-urlencoded"} if data else {})})
	try:
		with (opener or urllib.request.build_opener(_NoRedirect)).open(req, timeout=120) as r:
			raw = r.read()
	except urllib.error.HTTPError as e:
		raise Failure(_server_message(e.read()) or f"Frappe 答复 {e.code}") from None
	except urllib.error.URLError as e:
		raise Failure(f"连不上 Frappe（{FRAPPE}）：{e.reason}") from None
	return json.loads(raw) if raw else {}


def _server_message(raw):
	try:
		doc = json.loads(raw)
	except ValueError:
		return ""
	if not isinstance(doc, dict):
		return ""
	for item in json.loads(doc.get("_server_messages") or "[]"):
		try:
			return json.loads(item).get("message", "")
		except (ValueError, AttributeError):
			return str(item)
	return doc.get("exception", "") or doc.get("message", "")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
	def redirect_request(self, *a, **k):
		return None


def human_session():
	jar = http.cookiejar.CookieJar()
	op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), _NoRedirect)
	site, text = site_slip()
	try:
		op.open(site + "/api/method/sfw_components.identity.login?" + urllib.parse.urlencode({"slip": text}),
		        timeout=30)
	except urllib.error.HTTPError as e:
		if e.code not in (301, 302, 303):
			raise Failure(_server_message(e.read()) or f"用 SFW 身份登录 Frappe 失败（{e.code}）") from None
	return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), _NoRedirect)


def _logout(opener):
	try:
		_frappe_json("POST", "/api/method/logout", {}, opener=opener)
	except Failure:
		pass


def ai_headers():
	session = human_session()
	try:
		key = _frappe_json("POST", "/api/method/sfw_components.identity.my_ai_key", {}, opener=session)["message"]
	finally:
		_logout(session)
	return {"Authorization": f"token {key['api_key']}:{key['api_secret']}"}


def as_ai(dotted, **params):
	body = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for k, v in params.items()}
	return _frappe_json("POST", "/api/method/" + dotted, body, headers=ai_headers()).get("message")


def _safe_name(sent, ext):
	"""The file name a site sent, cut down to a plain name ending in `ext`: the site picks neither the folder nor the kind of file."""
	name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", os.path.basename((sent or "").replace("\\", "/"))).strip(" .") or "sheet"
	return name if name.lower().endswith(ext) else name + ext


def _download(path, query, folder, ext):
	"""Save what the site sends for `path` into `folder`, under the name the site gives it, as an `ext` file."""
	if not os.path.isdir(folder):
		raise Failure(f"没有这个文件夹：{folder}")
	req = urllib.request.Request(FRAPPE + path + "?" + urllib.parse.urlencode(query), headers=ai_headers())
	try:
		with urllib.request.build_opener(_NoRedirect).open(req, timeout=120) as r:
			raw = r.read()
			star = re.search(r"filename\*=UTF-8''([^;]+)", r.headers.get("Content-Disposition", ""), re.I)
			sent = urllib.parse.unquote(star.group(1)) if star else r.headers.get_filename()
	except urllib.error.HTTPError as e:
		raise Failure(_server_message(e.read()) or f"Frappe 答复 {e.code}") from None
	except urllib.error.URLError as e:
		raise Failure(f"连不上 Frappe（{FRAPPE}）：{e.reason}") from None
	target = os.path.join(folder, _safe_name(sent, ext))
	tmp = target + ".part"
	with open(tmp, "wb") as f:
		f.write(raw)
	os.replace(tmp, target)   # a newer copy of the same sheet takes the old one's place whole
	return target, len(raw)


def _json_arg(args, i, default):
	if len(args) <= i:
		return default
	try:
		value = json.loads(args[i])
	except ValueError:
		raise Failure(f"第 {i + 1} 个参数不是 JSON：{args[i]}") from None
	if not isinstance(value, dict):
		raise Failure(f"第 {i + 1} 个参数要是一个 JSON 对象（{{...}}）")
	return value


def _spec(args):
	if not args:
		raise Failure("要给规格文件的路径")
	try:
		with open(args[0], encoding="utf-8") as f:
			return json.load(f)
	except (OSError, ValueError) as e:
		raise Failure(f"读不了规格文件 {args[0]}：{e}") from None


def main(argv):
	if not argv or argv[0] in ("-h", "--help", "help"):
		return {"ok": True, "usage": __doc__}
	cmd, args = argv[0], argv[1:]
	if cmd == "whoami":
		session = human_session()
		try:
			return _frappe_json("GET", "/api/method/sfw_components.org.whoami", opener=session)["message"]
		finally:
			_logout(session)
	if cmd == "open":
		to = args[0] if args else "/desk"
		if not to.startswith("/") or to.startswith("//"):
			raise Failure("只能打开这个 Frappe 站点里的路径，比如 /desk/production-scheduling")
		site, text = site_slip()
		url = site + "/api/method/sfw_components.identity.login?" + urllib.parse.urlencode({"slip": text, "to": to})
		return {"ok": True, "url": url, "expires_in_s": 300,
		        "next": "立刻用 sfw_browser 的 show 打开这个地址；只能用一次，5 分钟内有效。"}
	if cmd == "actions":
		return as_ai("sfw_components.actions.list_actions", app=args[0])
	if cmd == "run":
		if len(args) < 2:
			raise Failure("用法：run <应用> <动作> [参数 JSON]")
		return as_ai("sfw_components.actions.run", app=args[0], action=args[1], params=_json_arg(args, 2, {}),
		             source=SOURCE)
	if cmd == "query":
		if not args:
			raise Failure("用法：query <类型> [筛选 JSON]")
		return as_ai("sfw_components.ontology.query", doctype=args[0], filters=_json_arg(args, 1, {}))
	if cmd == "sheets":
		if not args:
			raise Failure("用法：sheets <应用>")
		return as_ai("sfw_components.sheet.list_sheets", app=args[0])
	if cmd == "sheet":
		if len(args) < 4:
			raise Failure("用法：sheet <应用> <表> <记录号> <存到哪个文件夹>")
		query = {"app": args[0], "sheet": args[1], "name": args[2]}
		path, size = _download("/api/method/sfw_components.sheet.xlsx", query, args[3], ".xlsx")
		return {"ok": True, "file": path, "bytes": size,
		        "view": "/api/method/sfw_components.sheet.view?" + urllib.parse.urlencode(query),
		        "next": "告诉他文件存在哪。要给他看，用 open 打开 view 这个路径。"}
	if cmd == "contact":
		if len(args) < 2:
			raise Failure("用法：contact <人员编号> <要办的事> [原因]")
		return as_ai("sfw_components.actions.contact", person_id=args[0], about=args[1],
		             reason=args[2] if len(args) > 2 else "")
	if cmd == "log":
		return as_ai("sfw_components.actions.my_log")
	if cmd == "spec":
		if len(args) < 2:
			raise Failure("用法：spec <应用> <存到哪个文件夹>")
		if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", args[0]):
			raise Failure("应用名是小写英文，比如 order_scheduling")
		if not os.path.isdir(args[1]):
			raise Failure(f"没有这个文件夹：{args[1]}")
		got = as_ai("sfw_components.builder.spec", app=args[0])
		target = os.path.join(args[1], args[0] + ".json")
		with open(target + ".part", "w", encoding="utf-8") as f:
			json.dump(got["spec"], f, ensure_ascii=False, indent=1)
		os.replace(target + ".part", target)
		return {"ok": True, "file": target, "version": got.get("version"),
		        "next": "在这个文件上改，再 check、plan，他同意了再 apply。"}
	if cmd in ("check", "plan", "apply"):
		return as_ai("sfw_components.builder." + cmd, spec=_spec(args),
		             **({"message": "在 SFW 对话里搭建"} if cmd == "apply" else {}))
	raise Failure(f"不认识的命令：{cmd}（用 help 看用法）")


if __name__ == "__main__":
	try:
		FRAPPE, AUD = _config()
		DIRECTORY = FRAPPE
		out = main(sys.argv[1:])
	except Failure as e:
		print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
		sys.exit(1)
	except (OSError, ValueError, KeyError, TypeError) as e:
		print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
		sys.exit(1)
	print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
