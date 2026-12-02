"""End to end over real MCP stdio against a plain local Frappe site.

    FRAPPE_PLUGIN_CONFIG=/path/to/test-config.json python3 tests/frappe/test_server.py
The config points at a throwaway site (here plain.localhost:8091) whose key may do anything.
"""
import json
import os
import subprocess
import sys
import tempfile
import uuid

SERVER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "plugins", "frappe", "mcp", "server.py")
FAILED = []


def expect(ok, what, detail=""):
	print(("  ✓ " if ok else "  ✗ ") + what + ("" if ok else f"  ← {str(detail)[:300]}"))
	if not ok:
		FAILED.append(what)


class Mcp:
	def __init__(self, config):
		env = dict(os.environ, FRAPPE_PLUGIN_CONFIG=config)
		self.p = subprocess.Popen([os.environ.get("PYSERVER") or sys.executable, SERVER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
		self.n = 0

	def rpc(self, method, params=None):
		self.n += 1
		self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}) + "\n")
		self.p.stdin.flush()
		return json.loads(self.p.stdout.readline())

	def tool(self, tool_name, **args):
		r = self.rpc("tools/call", {"name": tool_name, "arguments": args})["result"]
		text = r["content"][0]["text"]
		try:
			return r["isError"], json.loads(text)
		except ValueError:
			return r["isError"], text

	def close(self):
		self.p.stdin.close()
		self.p.wait(timeout=10)


def main():
	config = os.path.abspath(os.environ["FRAPPE_PLUGIN_CONFIG"])
	m = Mcp(config)
	tag = uuid.uuid4().hex[:5]
	table, child = f"Plugin Test Order {tag}", f"Plugin Test Line {tag}"
	try:
		init = m.rpc("initialize", {"protocolVersion": "2025-06-18"})["result"]
		expect(init["serverInfo"]["name"] == "frappe" and "tools" in init["capabilities"], "握手", init)
		tools = {t["name"]: t for t in m.rpc("tools/list")["result"]["tools"]}
		expect(len(tools) == 11, "11 个工具", list(tools))
		expect(tools["frappe_list"]["annotations"]["readOnlyHint"] and tools["frappe_delete"]["annotations"]["destructiveHint"],
		       "读工具标只读、删工具标破坏性")
		err, st = m.tool("frappe_status")
		expect(not err and st["user"] and "System Manager" in st["roles"], "认得账号与角色", st)

		err, r = m.tool("frappe_save_doctype", name=child, istable=1, fields=[
			{"fieldname": "item", "fieldtype": "Data", "label": "品名", "reqd": 1, "in_list_view": 1},
			{"fieldname": "qty", "fieldtype": "Int", "label": "数量", "in_list_view": 1}])
		expect(not err and r.get("created") == child, "建子表", r)
		err, r = m.tool("frappe_save_doctype", name=table, autoname=f"PT{tag}-.###", fields=[
			{"fieldname": "customer", "fieldtype": "Data", "label": "客户", "reqd": 1, "in_list_view": 1},
			{"fieldname": "lines", "fieldtype": "Table", "label": "明细", "options": child}])
		expect(not err and r.get("created") == table, "建主表（带子表、自动编号）", r)
		err, r = m.tool("frappe_save_doctype", name=table, fields=[
			{"fieldname": "note", "fieldtype": "Small Text", "label": "备注", "insert_after": "customer"},
			{"fieldname": "customer", "label": "客户名称"}])
		expect(not err and r["added"] == ["note"] and r["changed"] == ["customer"], "加字段、改字段", r)
		err, d = m.tool("frappe_describe", doctype=table)
		names = [f.get("fieldname") for f in d["fields"]]
		expect(not err and names == ["customer", "note", "lines"] and d["fields"][0]["label"] == "客户名称", "字段顺序与内容", d)

		err, made = m.tool("frappe_create", doctype=table, values={"customer": "甲公司", "lines": [{"item": "螺丝", "qty": 5}]})
		expect(not err and made["name"].startswith(f"PT{tag}-") and made["url"].startswith("http"), "建记录（含子表行）", made)
		err, got = m.tool("frappe_get", doctype=table, name=made["name"])
		expect(not err and got["lines"][0]["item"] == "螺丝", "读记录", got)
		err, got = m.tool("frappe_update", doctype=table, name=made["name"], values={"note": "加急"})
		expect(not err and got["note"] == "加急", "改记录", got)
		err, rows = m.tool("frappe_list", doctype=table, filters=[["customer", "=", "甲公司"]], fields=["name", "note"])
		expect(not err and rows == [{"name": made["name"], "note": "加急"}], "按条件查", rows)
		err, n = m.tool("frappe_call", method="frappe.client.get_count", args={"doctype": table}, http_method="GET")
		expect(not err and n == 1, "调白名单接口", n)
		err, ls = m.tool("frappe_list_doctypes", search=f"Order {tag}")
		expect(not err and [x["name"] for x in ls] == [table], "列自定义表", ls)

		err, r = m.tool("frappe_save_doctype", name="User", fields=[{"fieldname": "x", "fieldtype": "Data"}])
		expect(err and "自带" in r, "系统自带类型不许改", r)
		err, r = m.tool("frappe_create", doctype=table, values={"note": "没有客户"})
		expect(err and "Frappe 答复" in r, "必填缺失：把 Frappe 的原因带回来", r)
		err, r = m.tool("frappe_call", method="../../etc")
		expect(err, "怪路径不发", r)
		err, r = m.tool("frappe_get", doctype=table)
		expect(err and "缺参数" in r, "缺参数说清楚", r)

		for doctype, name in ((table, made["name"]), ("DocType", table), ("DocType", child)):
			err, r = m.tool("frappe_delete", doctype=doctype, name=name)
			expect(not err, f"清理：删 {doctype} {name}", r)
	finally:
		m.close()

	real = json.load(open(config))
	for label, patch, want in (("错的钥匙被拒", {"api_secret": "nope"}, "Frappe 答复"),
	                           ("非本机的 http 不发钥匙", {"url": "http://example.com"}, "https"),
	                           ("带路径的地址不认", {"url": real["url"] + "/x"}, "https")):
		fd, path = tempfile.mkstemp(suffix=".json")
		with os.fdopen(fd, "w") as f:
			json.dump({**real, **patch}, f)
		m = Mcp(path)
		err, r = m.tool("frappe_status")
		expect(err and want in str(r), label, r)
		m.close()
		os.remove(path)
	m = Mcp("/nonexistent/config.json")
	err, r = m.tool("frappe_status")
	expect(err and "配置文件" in r, "没有配置时说清楚", r)
	m.close()
	print("\n" + ("全部通过" if not FAILED else f"{len(FAILED)} 项没过"))
	return 1 if FAILED else 0


if __name__ == "__main__":
	sys.exit(main())
