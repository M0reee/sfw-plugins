"""Build and use a disposable application against a standard Frappe site."""

import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

SERVER = Path(__file__).resolve().parents[2] / "plugins/frappe-builder/mcp/server.py"
sys.path.insert(0, str(SERVER.parent))
from server import Site  # noqa: E402


def exercise(call, site):
    tag = uuid4().hex[:8]
    prefix = f"Builder Integration {tag}"
    child, request, vendor = (f"{prefix} {suffix}" for suffix in ("Line", "Request", "Vendor"))
    workflow = f"{prefix} Approval"
    draft, approved, approve = (f"{prefix} {suffix}" for suffix in ("Draft", "Approved", "Approve"))
    role = "System Manager"
    resources = []
    try:
        identity = call("builder_status")
        assert identity["site"] == site.url and identity["user"] == site.user()

        resources.append(("DocType", child))
        call("builder_save_doctype", name=child, child_table=True, fields=[
            {"fieldname": "line_item", "fieldtype": "Data", "label": "Item", "reqd": 1},
        ])
        resources.append(("DocType", request))
        request_fields = [
            {"fieldname": "request_subject", "fieldtype": "Data", "label": "Subject", "reqd": 1},
            {"fieldname": "request_lines", "fieldtype": "Table", "label": "Items", "options": child},
            # A native field avoids the separately stored Custom Field Frappe creates by default.
            {"fieldname": "workflow_state", "fieldtype": "Link", "label": "Workflow State",
             "options": "Workflow State", "read_only": 1},
        ]
        call("builder_save_doctype", name=request, fields=request_fields)
        resources.append(("DocType", vendor))
        call("builder_save_doctype", name=vendor, fields=[
            {"fieldname": "vendor_label", "fieldtype": "Data", "label": "Vendor Name"},
        ])

        workspace_name = f"{prefix}-{identity['user']}"
        resources.append(("Workspace", workspace_name))
        workspace = call("builder_save_app", name=prefix, doctypes=[request])
        assert workspace["name"] == workspace_name and workspace["url"].startswith(site.url + "/desk/private/")
        call("builder_save_app", name=prefix, doctypes=[vendor])
        before = site.get("Workspace", workspace_name)
        call("builder_save_app", name=prefix, doctypes=[request, vendor])
        after = site.get("Workspace", workspace_name)
        assert [row["link_to"] for row in after["shortcuts"]] == [request, vendor]
        assert len(json.loads(after["content"])) == 2 and before["modified"] == after["modified"]
        page = site.call("frappe.desk.desktop.get_desktop_page", {
            "page": json.dumps({"name": workspace_name, "title": prefix, "public": 0}),
        })
        assert {row["link_to"] for row in page["shortcuts"]["items"]} == {request, vendor}

        resources.extend([("Workflow State", draft), ("Workflow State", approved),
                          ("Workflow Action Master", approve), ("Workflow", workflow)])
        args = {
            "name": workflow, "doctype": request,
            "states": [{"state": label, "allow_edit": role} for label in (draft, approved)],
            "transitions": [{"state": draft, "action": approve, "next_state": approved,
                             "allowed": role, "allow_self_approval": 1}],
        }
        assert call("builder_save_workflow", **args)["active"]
        before = site.get("Workflow", workflow)
        call("builder_save_workflow", **args)
        assert before["modified"] == site.get("Workflow", workflow)["modified"]

        created = call("builder_create_record", doctype=request, values={
            "request_subject": "Purchase office supplies",
            "request_lines": [{"line_item": "Paper"}],
        })["record"]
        record = created["name"]
        resources.append((request, record))
        assert created["request_lines"][0]["line_item"] == "Paper" and created["workflow_state"] == draft
        result = call("builder_run_transition", doctype=request, name=record, action=approve)
        assert result["record"]["workflow_state"] == approved

        note = {"fieldname": "request_note", "label": "Note", "fieldtype": "Small Text"}
        call("builder_save_doctype", name=request, fields=[note])
        before = site.get("DocType", request)
        call("builder_save_doctype", name=request, fields=[note])
        assert site.get("DocType", request)["modified"] == before["modified"]
        doc = call("builder_get_doctype", name=request)
        assert [field["fieldname"] for field in doc["fields"]] == [
            "request_subject", "request_lines", "workflow_state", "request_note",
        ]
        assert call("builder_list_records", doctype=request, fields=["name", "workflow_state"]) == [
            {"name": record, "workflow_state": approved},
        ]
    finally:
        errors = []
        for doctype, name in reversed(resources):
            try:
                if site.get(doctype, name, optional=True) is not None:
                    site.request("DELETE", site.resource(doctype, name))
            except Exception as error:
                errors.append(f"{doctype} {name}: {error}")
        try:
            if site.get("Custom Field", f"{request}-workflow_state", optional=True) is not None:
                errors.append(f"Workflow state field for {request} is still present")
        except Exception as error:
            errors.append(f"Could not verify workflow state field cleanup: {error}")
        if errors:
            print("Frappe cleanup failed: " + "; ".join(errors), file=sys.stderr)
            if sys.exc_info()[0] is None:
                raise RuntimeError("Frappe fixture cleanup failed")
    print("Frappe-builder built a native Frappe app, approved a record, and could retry without duplicates.")


def main():
    if "FRAPPE_BUILDER_CONFIG" not in os.environ:
        raise SystemExit("Set FRAPPE_BUILDER_CONFIG to the configuration for a disposable Frappe site.")
    with subprocess.Popen([sys.executable, str(SERVER)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as process:
        request_id = 0

        def request(method, params):
            nonlocal request_id
            request_id += 1
            process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": request_id,
                                            "method": method, "params": params}) + "\n")
            process.stdin.flush()
            response = json.loads(process.stdout.readline())
            assert response["id"] == request_id and "error" not in response, response
            return response["result"]

        def call(tool_name, **args):
            result = request("tools/call", {"name": tool_name, "arguments": args})
            content = result["content"][0]["text"]
            assert not result.get("isError"), f"{tool_name}: {content}"
            return json.loads(content)

        try:
            server = request("initialize", {"protocolVersion": "2025-06-18"})
            assert server["serverInfo"]["name"] == "frappe-builder"
            assert len(request("tools/list", {})["tools"]) == 8
            exercise(call, Site())
        finally:
            process.stdin.close()


if __name__ == "__main__":
    main()
