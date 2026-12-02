# 在 Codex 中使用 Frappe

Frappe 插件需要本机的 Python 3，以及一个已经部署的标准 Frappe 站点。

## 安装

在支持 `codex plugin` 的 Codex CLI 中运行以下命令。如果已添加 `sfw-official` 市场，直接安装插件即可。

```sh
codex plugin marketplace add https://github.com/M0reee/sfw-plugins.git
codex plugin add frappe@sfw-official
```

## 配置站点

在目标 Frappe 站点生成 API Key 和 API Secret。将站点地址和凭据保存在本机的 `~/.config/frappe-codex/config.json`，文件权限设为 `600`。

```json
{
  "url": "https://frappe.example.com",
  "api_key": "YOUR_API_KEY",
  "api_secret": "YOUR_API_SECRET"
}
```

远程站点需要 HTTPS。本机测试站点可用 HTTP。Frappe 按 API 用户的角色校验每个操作。

打开一个新的 Codex 会话，然后输入「用 Frappe 插件检查当前连接」。`frappe_status` 会返回站点地址、当前用户和角色。可以接着输入「读取一个我有权限查看的 DocType 定义」。

## 运行集成测试

准备一个可丢弃的本地 Frappe 站点和具备 `System Manager` 角色的 API 用户。测试会创建和删除测试表与记录。在仓库根目录运行以下命令，并按实际情况替换配置路径和本机站点名称。

```sh
no_proxy=plain.localhost,localhost,127.0.0.1 \
  FRAPPE_PLUGIN_CONFIG=/path/to/test-config.json \
  python3 tests/frappe/test_server.py
```
