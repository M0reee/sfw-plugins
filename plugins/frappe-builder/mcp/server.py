#!/usr/bin/env python3
"""Frappe-builder: an MCP interface to a standard Frappe site, for any Codex."""

import json
import os
import re
import sys
import uuid
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

VERSION = "0.1.0"
DEFAULT_CONFIG = "~/.config/frappe-codex/config.json"
NUMERIC_PERMISSIONS = {"read", "write", "create", "delete", "submit", "cancel", "amend"}


class Failure(Exception):
    pass


class SiteError(Failure):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(f"Frappe HTTP {code}: {detail}")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def frappe_error(raw):
    try:
        response = json.loads(raw)
        messages = [
            json.loads(message).get("message")
            for message in json.loads(response.get("_server_messages") or "[]")
        ]
        return "；".join(filter(None, messages)) or response.get("exc_type") or "请求失败"
    except (ValueError, AttributeError, TypeError):
        return "请求失败"


class Site:
    def __init__(self):
        path = Path(os.environ.get("FRAPPE_BUILDER_CONFIG") or
                    os.environ.get("SFW_BUILDER_CONFIG") or
                    os.environ.get("FRAPPE_PLUGIN_CONFIG") or DEFAULT_CONFIG).expanduser()
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
            url = config["url"].rstrip("/")
            parts = urlsplit(url)
            host = parts.hostname or ""
            if parts.port is not None and parts.port < 1:
                raise ValueError("invalid port")
            key, secret = config["api_key"], config["api_secret"]
            if not all(isinstance(value, str) and value and not any(c.isspace() for c in value)
                       for value in (key, secret)):
                raise ValueError("invalid credentials")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            raise Failure(f"请在 {path} 配置 Frappe 的 url、api_key 和 api_secret。") from None

        local = host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".localhost")
        if (not host or parts.path or parts.username is not None or parts.query or parts.fragment
                or parts.scheme not in ({"http", "https"} if local else {"https"})):
            raise Failure("请填写 Frappe 站点根地址。远程站点需使用 HTTPS。")

        self.url = url
        self.headers = {"Authorization": f"token {key}:{secret}", "Accept": "application/json",
                        "Content-Type": "application/json"}
        self.opener = build_opener(NoRedirect(), ProxyHandler({})) if local else build_opener(NoRedirect())

    def request(self, method, path, body=None, query=None):
        if query:
            path += "?" + urlencode({k: json.dumps(v) if isinstance(v, list) else v for k, v in query.items()})
        data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
        req = Request(self.url + path, data=data, method=method, headers=self.headers)
        try:
            with self.opener.open(req, timeout=30) as response:
                return json.load(response)
        except HTTPError as error:
            with error:
                detail = "站点返回重定向" if 300 <= error.code < 400 else frappe_error(error.read())
            raise SiteError(error.code, detail) from None
        except (URLError, TimeoutError):
            raise Failure(f"无法连接 Frappe 站点 {self.url}。") from None
        except ValueError:
            raise Failure("Frappe 返回了无法解析的响应。") from None

    @staticmethod
    def resource(doctype, name=None):
        path = "/api/resource/" + quote(doctype, safe="")
        return path if name is None else path + "/" + quote(name, safe="")

    def get(self, doctype, name, optional=False):
        try:
            return self.request("GET", self.resource(doctype, name))["data"]
        except SiteError as error:
            if error.code == 404 and optional:
                return None
            raise

    def list(self, doctype, fields, filters, limit=20):
        return self.request("GET", self.resource(doctype), query={
            "fields": fields, "filters": filters, "limit_page_length": limit,
        })["data"]

    def create(self, doctype, data):
        return self.request("POST", self.resource(doctype), body=data)["data"]

    def ensure(self, doctype, name, creation):
        existing = self.get(doctype, name, optional=True)
        if existing is not None:
            return existing
        try:
            return self.create(doctype, creation)
        except SiteError as error:
            if error.code in {409, 417}:
                existing = self.get(doctype, name, optional=True)
                if existing is not None:
                    return existing
            raise

    def update(self, doctype, current, changes):
        if not changes:
            return current
        return self.request("PUT", self.resource(doctype, current["name"]), body={
            **changes, "modified": current["modified"],
        })["data"]

    def call(self, path, body=None):
        return self.request("POST" if body is not None else "GET", "/api/method/" + path, body)["message"]

    def user(self):
        user = self.call("frappe.auth.get_logged_user")
        if not user or user == "Guest":
            raise Failure("Frappe 未识别 API 用户，请检查配置中的 API 凭据。")
        return user

    def desk(self, label, name=None, private=False):
        slug = label.strip().lower().replace(" ", "-")
        route = ("private/" if private else "") + quote(slug, safe="")
        if name is not None:
            route += "/" + quote(name, safe="")
        return f"{self.url}/desk/{route}"


def changes_for(current, wanted):
    return {key: value for key, value in wanted.items() if not matches(current.get(key), value)}


def matches(existing, wanted):
    if isinstance(wanted, list):
        return (isinstance(existing, list) and len(existing) == len(wanted)
                and all(matches(a, b) for a, b in zip(existing, wanted)))
    if isinstance(wanted, dict):
        return isinstance(existing, dict) and not changes_for(existing, wanted)
    return existing == wanted


def status(site):
    return {"site": site.url, "user": site.user()}


def doc_type(site, name):
    doc = site.get("DocType", name)
    keys = ("name", "module", "custom", "istable", "issingle", "is_submittable", "autoname", "fields", "permissions")
    return {key: doc.get(key) for key in keys} | {"url": site.desk(doc["name"])}


def save_doctype(site, name, fields, module=None, child_table=None, submittable=None, autoname=None, permissions=None):
    if not fields:
        raise Failure("至少提供一个字段。")
    fieldnames = [field["fieldname"] for field in fields]
    if len(set(fieldnames)) != len(fields) or any(not re.fullmatch(r"[a-z][a-z0-9_]*", key) for key in fieldnames):
        raise Failure("fieldname 必须是互不重复的小写英文标识符。")

    options = {key: value for key, value in {
        "module": module, "istable": child_table, "is_submittable": submittable,
        "autoname": autoname, "permissions": permissions,
    }.items() if value is not None}
    current = site.ensure("DocType", name, {
        "name": name, "module": "Custom", "custom": 1, "fields": fields,
        "permissions": [] if child_table else [{"role": "System Manager", "read": 1, "write": 1, "create": 1}],
        **options,
    })
    if not current.get("custom"):
        raise Failure(f"{name} 是系统 DocType，请使用独立的自定义 DocType。")
    merged = {field["fieldname"]: field for field in current["fields"]}
    for field in fields:
        key = field["fieldname"]
        merged[key] = {**merged.get(key, {}), **field}
    current = site.update("DocType", current, changes_for(current, {"fields": list(merged.values()), **options}))
    return {"name": current["name"], "fields": [field["fieldname"] for field in current["fields"]],
            "url": site.desk(current["name"])}


def save_workflow(site, name, doctype, states, transitions, active=True):
    site.get("DocType", doctype)
    current = site.get("Workflow", name, optional=True)
    if current and current["document_type"] != doctype:
        raise Failure(f"审批流 {name} 属于 {current['document_type']}，请使用另一个名称。")
    if active:
        other = site.list("Workflow", ["name"], [
            ["document_type", "=", doctype], ["is_active", "=", 1], ["name", "!=", name],
        ], limit=1)
        if other:
            raise Failure(f"{doctype} 已启用审批流 {other[0]['name']}，请使用该审批流的名称进行更新。")

    state_names = {state["state"] for state in states}
    if not states or len(state_names) != len(states) or states[0].get("doc_status", 0) != 0:
        raise Failure("审批流需要互不重复的状态，且第一个状态的 doc_status 必须为 0。")
    if not transitions or any(row["state"] not in state_names or row["next_state"] not in state_names for row in transitions):
        raise Failure("请定义至少一个流转。起始和目标状态需出现在 states 中。")

    for role in sorted({state["allow_edit"] for state in states} | {row["allowed"] for row in transitions}):
        site.get("Role", role)
    for state in states:
        site.ensure("Workflow State", state["state"], {"workflow_state_name": state["state"]})
    for action in sorted({row["action"] for row in transitions}):
        site.ensure("Workflow Action Master", action, {"workflow_action_name": action})

    values = {
        "is_active": int(active),
        "states": [{**state, "doc_status": str(state.get("doc_status", 0))} for state in states],
        "transitions": transitions,
    }
    current = current or site.ensure("Workflow", name, {
        "workflow_name": name, "document_type": doctype, "workflow_state_field": "workflow_state", **values,
    })
    if current["document_type"] != doctype:
        raise Failure(f"审批流 {name} 已被其他 DocType 使用。")
    saved = site.update("Workflow", current, changes_for(current, values))
    return {"name": saved["name"], "doctype": doctype, "active": bool(saved["is_active"]),
            "url": site.desk("Workflow", saved["name"])}


def workspace_content(current, doctypes):
    shortcuts = list(current.get("shortcuts") or [])
    by_label = {row["label"]: row for row in shortcuts}
    content = json.loads(current.get("content") or "[]")
    placed = {(block.get("data") or {}).get("shortcut_name")
              for block in content if block.get("type") == "shortcut"}
    for doctype in doctypes:
        existing = by_label.get(doctype)
        if existing and (existing.get("type"), existing.get("link_to")) != ("DocType", doctype):
            raise Failure(f"工作区已有名为 {doctype} 的其他快捷方式。")
        if existing is None:
            shortcuts.append({"label": doctype, "type": "DocType", "link_to": doctype, "doc_view": "List"})
        if doctype not in placed:
            content.append({"id": uuid.uuid4().hex[:10], "type": "shortcut",
                            "data": {"shortcut_name": doctype, "col": 4}})

    values = {"shortcuts": shortcuts}
    if set(doctypes) - placed:
        values["content"] = json.dumps(content, ensure_ascii=False, separators=(",", ":"))
    return values


def save_app(site, name, doctypes, module=None, public=False, roles=None):
    if not doctypes or len(set(doctypes)) != len(doctypes):
        raise Failure("请提供至少一个 DocType，同一个 DocType 只需列一次。")
    for doctype in doctypes:
        if site.get("DocType", doctype).get("istable"):
            raise Failure(f"{doctype} 是子表，请将包含它的主表加入工作区。")

    user = site.user()
    label = name if public else f"{name}-{user}"
    values = {}
    if module is not None:
        values["module"] = module
    if roles is not None and not public:
        raise Failure("roles 适用于共享工作区。要共享工作区，请指定 public。")
    if roles is not None:
        values["roles"] = [{"role": role} for role in roles]

    current = site.ensure("Workspace", label, {
        "label": label, "title": name, "module": "Custom", "type": "Workspace",
        "public": int(public), "for_user": "" if public else user,
        **workspace_content({}, doctypes), **values,
    })
    if current.get("standard") or current.get("type") != "Workspace":
        raise Failure(f"{name} 不是可编辑的自定义工作区，请使用另一个名称。")
    if bool(current.get("public")) != public or (not public and current.get("for_user") != user):
        raise Failure(f"{name} 已由其他用户使用，请使用另一个名称。")

    desired = {**workspace_content(current, doctypes), **values}
    saved = site.update("Workspace", current, changes_for(current, desired))
    public = bool(saved["public"])
    return {"name": saved["name"], "public": public, "doctypes": [
        row["link_to"] for row in saved["shortcuts"] if row["type"] == "DocType"
    ], "url": site.desk(saved["name"] if public else saved["title"], private=not public)}


def list_records(site, doctype, fields=None, filters=None, limit=20):
    return site.list(doctype, fields or ["name", "modified"], filters or [], limit=min(max(limit, 1), 100))


def create_record(site, doctype, values):
    created = site.create(doctype, values)
    return {"record": created, "url": site.desk(doctype, created["name"])}


def run_transition(site, doctype, name, action):
    record = site.get(doctype, name)
    changed = site.call("frappe.model.workflow.apply_workflow", {"doc": record, "action": action})
    return {"record": changed, "url": site.desk(doctype, name)}


def obj(properties, required=(), additional=False):
    return {"type": "object", "properties": properties, "required": list(required),
            "additionalProperties": additional}


def array(items):
    return {"type": "array", "items": items}


def tool(handler, description, schema, readonly=False):
    return handler, description, schema, readonly


TEXT = {"type": "string", "minLength": 1}
STRING = {"type": "string"}
BOOL = {"type": "boolean"}
FLAG = {"type": "integer", "enum": [0, 1]}
FIELD = obj({
    "fieldname": TEXT, "fieldtype": TEXT, "label": TEXT, "options": STRING, "default": STRING,
    "reqd": FLAG, "unique": FLAG, "in_list_view": FLAG, "read_only": FLAG,
    "description": STRING, "fetch_from": STRING, "depends_on": STRING,
}, ("fieldname", "fieldtype", "label"))
PERMISSION = obj({"role": TEXT, **{key: FLAG for key in sorted(NUMERIC_PERMISSIONS)}}, ("role",))
STATE = obj({"state": TEXT, "allow_edit": TEXT, "doc_status": {"type": "integer", "enum": [0, 1, 2]}},
            ("state", "allow_edit"))
TRANSITION = obj({
    "state": TEXT, "action": TEXT, "next_state": TEXT, "allowed": TEXT, "allow_self_approval": FLAG,
}, ("state", "action", "next_state", "allowed"))

TOOLS = {
    "builder_status": tool(status, "检查当前连接的标准 Frappe 站点及 API 用户。", obj({}), True),
    "builder_get_doctype": tool(doc_type, "读取 Frappe DocType 的字段和权限。", obj({"name": TEXT}, ("name",)), True),
    "builder_save_doctype": tool(save_doctype, "新建或更新标准 Frappe 的自定义 DocType，保留未指定的字段。", obj({
        "name": TEXT, "fields": array(FIELD), "module": TEXT, "child_table": BOOL,
        "submittable": BOOL, "autoname": TEXT, "permissions": array(PERMISSION),
    }, ("name", "fields"))),
    "builder_save_workflow": tool(save_workflow, "保存标准 Frappe 审批流，为该审批流设置完整的状态和流转。", obj({
        "name": TEXT, "doctype": TEXT, "states": array(STATE), "transitions": array(TRANSITION), "active": BOOL,
    }, ("name", "doctype", "states", "transitions"))),
    "builder_save_app": tool(save_app, "创建原生 Frappe 工作区或向现有工作区添加 DocType 快捷方式。", obj({
        "name": TEXT, "doctypes": array(TEXT), "module": TEXT, "public": BOOL, "roles": array(TEXT),
    }, ("name", "doctypes"))),
    "builder_list_records": tool(list_records, "查询用户有权读取的 Frappe 记录。filters 用标准 Frappe 过滤条件。", obj({
        "doctype": TEXT, "fields": array(TEXT), "filters": array({"type": "array"}), "limit": {"type": "integer"},
    }, ("doctype",)), True),
    "builder_create_record": tool(create_record, "使用 Frappe 创建一条记录。", obj({
        "doctype": TEXT, "values": obj({}, additional=True),
    }, ("doctype", "values"))),
    "builder_run_transition": tool(run_transition, "以当前 API 用户对一条记录执行审批流动作。", obj({
        "doctype": TEXT, "name": TEXT, "action": TEXT,
    }, ("doctype", "name", "action"))),
}


def handle(message):
    method = message.get("method")
    params = message.get("params") or {}
    if method == "initialize":
        supported = {"2024-11-05", "2025-03-26", "2025-06-18"}
        requested = params.get("protocolVersion")
        return {"protocolVersion": requested if requested in supported else "2025-06-18",
                "capabilities": {"tools": {}}, "serverInfo": {"name": "frappe-builder", "version": VERSION}}
    if method == "tools/list":
        return {"tools": [
            {"name": name, "description": description, "inputSchema": schema, "annotations": {
                "readOnlyHint": readonly, "destructiveHint": not readonly, "openWorldHint": True,
            }}
            for name, (_, description, schema, readonly) in TOOLS.items()
        ]}
    if method == "tools/call":
        try:
            name = params.get("name")
            if name not in TOOLS:
                raise Failure(f"未知工具 {name}。")
            args = params.get("arguments") or {}
            if not isinstance(args, dict):
                raise Failure("工具参数必须是对象。")
            result = TOOLS[name][0](Site(), **args)
            return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
        except Failure as error:
            return {"isError": True, "content": [{"type": "text", "text": str(error)}]}
        except (TypeError, KeyError, ValueError):
            return {"isError": True, "content": [{"type": "text", "text": "工具参数或 Frappe 响应格式不符。"}]}
    if method == "ping":
        return {}
    return None


def main():
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict) or "id" not in message:
            continue
        result = handle(message)
        reply = {"jsonrpc": "2.0", "id": message["id"]}
        if result is None:
            reply["error"] = {"code": -32601, "message": "Method not found"}
        else:
            reply["result"] = result
        print(json.dumps(reply, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
