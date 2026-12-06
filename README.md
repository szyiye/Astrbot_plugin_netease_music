# astrbot-plugin-netease-music

AstrBot 网易云音乐开放平台插件。插件会按 `@music163/ncm-cli` 0.1.7 使用的请求模型，组装 `appId`、`signType`、`timestamp`、`device`、`bizContent` 和 RSA2 `sign`，再通过 HTTP POST 调用网易云开放平台。

## 配置

在 AstrBot Dashboard 填写：

- `AppID`：网易云音乐开放平台 AppID
- `PrivateKey`：对应的 PEM 私钥。单行粘贴也可以，插件会还原 `\\n`
- `AppSecret`：可选。保留该配置项以兼容网易云开放平台凭证；RSA2 请求签名使用 `PrivateKey`
- `PubKey`：可选。用于保留完整凭证配置；请求签名使用 `PrivateKey`
- `BaseURL`：默认 `https://open-api.music.163.com`，通常不需要修改

不要把真实凭证写入代码、README、YAML、测试样例或 Git。若凭证曾经出现在公开聊天、Issue、日志或提交历史中，应立即在网易云开放平台撤销并重新生成。

## 使用

```text
/网易云 <API方法> [JSON参数]
```

示例：

```text
/网易云 music.search {"keyword":"周杰伦"}
```

`<API方法>` 和参数结构取决于网易云音乐开放平台账号开通的 API。插件返回接口 JSON，便于继续扩展成更友好的搜索、播放和歌单指令。

## 请求实现

`main.py` 中的 `NeteaseOpenApi`：

1. JSON 紧凑序列化 `device` 与 `bizContent`。
2. 对除 `sign` 外的参数按键名排序，并用 URL 编码拼接。
3. 使用 Dashboard 的 PEM `PrivateKey` 通过 RSA PKCS#1 v1.5 + SHA-256 签名。
4. Base64 编码签名后，以表单字段发送 POST 请求。

请求和签名逻辑来自 npm 包 `@music163/ncm-cli@0.1.7` 的发布包逆向结果。发布包还包含登录、播放器和业务封装；本插件只复现开放平台请求层，不保存网易云用户扫码登录会话。
