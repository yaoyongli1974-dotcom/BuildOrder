# 50 · 自定义 OpenAI 兼容模型接入

## 50.1 配置

后端读取以下环境变量（可放 `backend/.env`，该文件已 gitignore，不入库）：

```bash
AI_MODEL_PROVIDER=http-model
AI_MODEL_ENDPOINT=http://127.0.0.1:3065/v1
AI_MODEL_TOKEN=sk-***
AI_MODEL_NAME=hy3-preview
AI_TIMEOUT_SECONDS=60
```

`AI_MODEL_ENDPOINT` 可以填基础地址（`.../v1`）或完整 `.../chat/completions`；基础地址会自动补 `/chat/completions`。

## 50.2 查询与测试

```
GET  /api/v1/ai/providers        # 返回 endpoint/model/reliability，不返回 token
POST /api/v1/ai/providers/test   # 系统管理员；最小连通性测试
```

测试返回示例：

```json
{"ok": true, "model": "hy3-preview", "content": "OK", "usage": {...}}
```

失败时返回 `{"ok": false, "error": "供应商 HTTP 400: ..."}`，保留上游错误体，便于排查；**不包含 API Key**。

## 50.3 本次实测结果与阻塞

- 模型列表可用：`GET http://127.0.0.1:3065/v1/models` 返回 `hy3-preview`；
- 但真实对话请求被上游拒绝：

```
model [hy3-preview] is not allowed for user type [personal_free_user]
```

说明 API Key 所在账号为个人免费用户，当前模型要求更高账号类型或开通权限。应用侧已经接通（地址、鉴权、模型名、超时、错误体回传均正常），剩下是供应商账号权限问题，不是代码问题。

在权限开通前，AI 建议会自动降级到本地规则引擎，不会阻断填表。

## 50.4 代码改动

- `Settings` 增加 `AI_MODEL_PROVIDER/ENDPOINT/TOKEN/NAME`；
- `HttpModelProvider` 优先读 Settings，并自动补全 `/chat/completions`；
- `providers_info()` 返回 endpoint/model（不含 token）；
- 新增 `HttpModelProvider.ping()` 与管理员测试接口；
- `HTTPError` 现在回传上游错误体（截断 500 字符），便于定位 400/403；
- 新增 `backend/tests/test_v21_model_provider.py` 3 用例。

## 50.5 下一步

1. 在供应商侧把 Key 升级/开通 `hy3-preview` 权限；
2. 重新调用 `POST /api/v1/ai/providers/test`，返回 `ok=true` 后，再把 AI 建议接入资料员模式的字段推荐；
3. 模型输出仍需经过现有 `validate_suggestions` 白名单校验，不直接写入表格。
