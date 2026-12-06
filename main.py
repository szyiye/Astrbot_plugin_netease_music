import base64
import json
import time
from typing import Any, AsyncIterator, Dict, Optional
from urllib.parse import quote_plus

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
except ImportError:  # pragma: no cover - reported clearly at runtime
    hashes = serialization = padding = None

try:
    import aiohttp
except ImportError:  # pragma: no cover - AstrBot normally provides it
    aiohttp = None

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register


DEFAULT_BASE_URL = "https://open-api.music.163.com"
DEFAULT_DEVICE = {
    "deviceType": "Web",
    "os": "Linux",
    "appVer": "1.0.0",
    "channel": "AstrBot",
    "model": "AstrBot",
    "brand": "AstrBot",
    "osVer": "1",
}


def _setting(config: Dict[str, Any], *names: str, default: Any = "") -> Any:
    for name in names:
        value = config.get(name)
        if value not in (None, ""):
            return value
    return default


def _canonical_params(params: Dict[str, Any]) -> str:
    """Sort and URL-encode all request fields except sign."""
    items = []
    for key in sorted(params):
        if key == "sign" or params[key] is None:
            continue
        value = params[key]
        if not isinstance(value, str):
            value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        items.append(f"{quote_plus(str(key), safe='')}={quote_plus(value, safe='')}")
    return "&".join(items)


def _rsa_sign(private_key: str, text: str) -> str:
    if serialization is None:
        raise RuntimeError("缺少 cryptography 依赖，无法使用 PrivateKey 签名")
    key_text = private_key.strip().replace("\\n", "\n")
    key = serialization.load_pem_private_key(key_text.encode(), password=None)
    signature = key.sign(text.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
    return base64.b64encode(signature).decode("ascii")


class NeteaseOpenApi:
    def __init__(self, app_id: str, private_key: str, base_url: str = DEFAULT_BASE_URL):
        self.app_id = app_id.strip()
        self.private_key = private_key.strip()
        self.base_url = base_url.rstrip("/")

    def make_request(self, method: str, biz_content: Dict[str, Any]) -> Dict[str, str]:
        del method  # The method is the URL path; it is not part of the signed fields.
        params = {
            "appId": self.app_id,
            "signType": "RSA2",
            "timestamp": str(int(time.time() * 1000)),
            "device": json.dumps(DEFAULT_DEVICE, ensure_ascii=False, separators=(",", ":")),
            "bizContent": json.dumps(biz_content, ensure_ascii=False, separators=(",", ":")),
        }
        params["sign"] = _rsa_sign(self.private_key, _canonical_params(params))
        return params

    async def call(self, method: str, biz_content: Dict[str, Any]) -> Dict[str, Any]:
        if aiohttp is None:
            raise RuntimeError("缺少 aiohttp 依赖，无法向网易云发送请求")
        payload = self.make_request(method, biz_content)
        url = f"{self.base_url}/{method.lstrip('/')}"
        timeout = aiohttp.ClientTimeout(total=30)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                url,
                data=payload,
                headers={
                    "Accept": "application/json",
                    "User-Agent": "AstrBot-NeteaseMusic/1.0",
                    "Referer": "https://music.163.com/",
                },
            ) as response:
                text = await response.text()
                if response.status >= 400:
                    raise RuntimeError(f"网易云 API HTTP {response.status}: {text[:300]}")
                try:
                    data = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise RuntimeError(f"网易云 API 返回非 JSON: {text[:300]}") from exc
                if isinstance(data, dict) and data.get("code") not in (None, 0, "0"):
                    message = data.get("message") or data.get("msg") or "未知错误"
                    raise RuntimeError(f"网易云 API 错误 {data.get('code')}: {message}")
                return data


@register(
    "netease_music",
    "AstrBot",
    "网易云音乐开放平台插件（需要 Dashboard 配置 AppID 和 PrivateKey）",
    "1.0.0",
)
class NeteaseMusicPlugin(Star):
    def __init__(self, context: Context):
        super().__init__(context)
        self.api: Optional[NeteaseOpenApi] = None

    async def initialize(self):
        config: Dict[str, Any] = {}
        raw = getattr(self, "config", None)
        if isinstance(raw, dict):
            config = raw
        elif raw is not None and hasattr(raw, "get"):
            config = dict(raw)

        app_id = str(_setting(config, "AppID", "app_id", "appId"))
        private_key = str(_setting(config, "PrivateKey", "private_key", "privateKey"))
        # AppSecret/PubKey belong to the platform credential set. RSA2 signing
        # uses PrivateKey; accept the other fields for Dashboard compatibility.
        _ = _setting(config, "AppSecret", "app_secret", "appSecret")
        _ = _setting(config, "PubKey", "pub_key", "pubKey")
        base_url = str(_setting(config, "BaseURL", "base_url", "baseUrl", default=DEFAULT_BASE_URL))
        if app_id and private_key:
            self.api = NeteaseOpenApi(app_id, private_key, base_url)
        else:
            logger.warning("网易云插件未配置 AppID/PrivateKey，请在 AstrBot Dashboard 填写。")

    @filter.command("网易云")
    async def netease(self, event: AstrMessageEvent) -> AsyncIterator[Any]:
        """调用网易云开放平台方法：/网易云 <method> <JSON参数>。"""
        if self.api is None:
            yield event.plain_result("请先在 AstrBot Dashboard 配置 AppID 和 PrivateKey。")
            return

        parts = event.message_str.strip().split(maxsplit=2)
        if len(parts) < 2:
            yield event.plain_result('用法：/网易云 <API方法> [JSON参数]\n例如：/网易云 music.search {"keyword":"周杰伦"}')
            return
        method = parts[1]
        content: Dict[str, Any] = {}
        if len(parts) == 3:
            try:
                parsed = json.loads(parts[2])
                if not isinstance(parsed, dict):
                    raise ValueError("参数必须是 JSON 对象")
                content = parsed
            except (json.JSONDecodeError, ValueError) as exc:
                yield event.plain_result(f"JSON 参数错误：{exc}")
                return
        try:
            result = await self.api.call(method, content)
            output = json.dumps(result, ensure_ascii=False, indent=2)
            yield event.plain_result(output[:6000])
        except Exception as exc:
            logger.exception("网易云 API 调用失败")
            yield event.plain_result(f"网易云请求失败：{exc}")

    async def terminate(self):
        self.api = None
