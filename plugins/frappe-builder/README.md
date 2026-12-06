# Frappe-builder

Frappe-builder 把业务需求搭成 Frappe 的表单、审批流和工作区，可以在任意 Codex 里用。它直接调用标准 Frappe API，不依赖 SFW，需要 Python 3.9 或更新版本和一个 Frappe 站点。

要在 SFW 里以公司账号使用公司的应用，请用另一个插件 `sfw-builder`。

## 安装

如果 Codex 还没有 `sfw-official` 市场，先添加它。

```sh
codex plugin marketplace add https://github.com/M0reee/sfw-plugins.git
```

安装插件。先刷新市场再运行安装命令。

```sh
codex plugin marketplace upgrade sfw-official
codex plugin add frappe-builder@sfw-official
```

## 连接 Frappe

在 Frappe 为有相应权限的用户生成 API Key 和 API Secret。把站点地址和凭据保存在本机 `~/.config/frappe-codex/config.json`，文件权限设为 `600`。也可以用环境变量 `FRAPPE_BUILDER_CONFIG` 指向另一个配置。远程站点使用 HTTPS。

```json
{
  "url": "https://frappe.example.com",
  "api_key": "YOUR_API_KEY",
  "api_secret": "YOUR_API_SECRET"
}
```

## 搭建应用

在新 Codex 会话里输入「用 Frappe-builder 搭一个采购申请应用，记录申请内容和金额，包含草稿和已批准两种状态」。Codex 会按照你的需求建表、配置标准审批流、建立工作区入口。

- 建表、配置审批的能力取决于 API 用户在 Frappe 的角色。
- 工作区默认属于当前 API 用户。需要团队入口时，在需求里说明要共享给哪些角色。共享工作区的 API 用户需要 Frappe 的 `Workspace Manager` 角色。工作区可见性和记录权限分别由 Frappe 管理。
- 打开插件给出的链接时，在浏览器里使用有权访问该工作区的 Frappe 账号。

## 集成测试

在仓库根目录运行测试。请使用可丢弃的标准 Frappe 站点和拥有 `System Manager` 角色的 API 用户。测试会创建并清理带独立前缀的工作区、审批流、表和记录。

```sh
FRAPPE_BUILDER_CONFIG=/path/to/test-config.json python3 tests/frappe-builder/test_builder.py
```
