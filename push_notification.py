import os
import sys
import time

import requests

# 默认在触发 HTTP 429 限流时的等待秒数与最大等待上限
DEFAULT_RETRY_AFTER_SECONDS = 60
MAX_RETRY_AFTER_SECONDS = 120
MAX_ATTEMPTS = 2


def _parse_retry_after(header_value):
    """解析 Retry-After 响应头：若为有效正数则限制在 120 秒以内，否则回退为默认 60 秒。"""
    if header_value is None:
        return DEFAULT_RETRY_AFTER_SECONDS
    try:
        seconds = float(str(header_value).strip())
        if seconds > 0:
            return min(seconds, MAX_RETRY_AFTER_SECONDS)
    except (TypeError, ValueError):
        pass
    return DEFAULT_RETRY_AFTER_SECONDS


def _sanitize_error(error, api_key):
    """移除错误文本中可能包含的 API Key，避免在 CI 日志中泄露密钥。"""
    text = str(error)
    if api_key:
        text = text.replace(api_key, "***")
    return text


def send_notification(message):
    api_key = os.environ.get("NOTIFYX_API_KEY")
    if not api_key:
        return "NotifyX: NOTIFYX_API_KEY is not configured."

    url = f"https://www.notifyx.cn/api/v1/send/{api_key}"
    data = {
        "title": "皎月连签到",
        "content": message,
    }

    # 最多尝试 2 次：首次遇到 429 限流时等待后重试一次；其余错误直接记录告警并优雅退出
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = requests.post(url, json=data, timeout=30)
        except requests.RequestException as exc:
            # 捕获网络超时、连接失败等异常，脱敏后返回告警，避免因推送失败导致 CI 报错
            safe_err = _sanitize_error(exc, api_key)
            return f"Warning: NotifyX notification failed due to network error ({type(exc).__name__}: {safe_err}). Skipping notification so CI remains green."

        if response.status_code == 429:
            if attempt < MAX_ATTEMPTS:
                # 首次遇到 429 限流：优先读取 Retry-After（上限 120 秒），否则默认等待 60 秒后重试一次
                wait_seconds = _parse_retry_after(response.headers.get("Retry-After"))
                print(
                    f"Warning: NotifyX returned HTTP 429 (Too Many Requests). "
                    f"Waiting {wait_seconds:g}s before retrying (attempt {attempt}/{MAX_ATTEMPTS})..."
                )
                time.sleep(wait_seconds)
                continue
            # 重试后仍然触发 429，仅输出告警而不抛出异常，确保签到成功时 CI 保持绿色
            return (
                "Warning: NotifyX notification failed with HTTP 429 (Too Many Requests) "
                "after retry. Skipping notification so CI remains green."
            )

        try:
            response.raise_for_status()
            return response.text
        except requests.HTTPError:
            # 非 429 的 HTTP 异常：仅记录状态码与原因，不输出包含密钥的请求 URL，也不中断 CI
            return (
                f"Warning: NotifyX notification failed with HTTP {response.status_code} "
                f"({response.reason}). Skipping notification so CI remains green."
            )

    return "Warning: NotifyX notification did not complete. Skipping notification so CI remains green."


if __name__ == "__main__":
    if len(sys.argv) > 1:
        checkin_message = sys.argv[1]
        print(send_notification(checkin_message))
    else:
        print("Usage: python push_notification.py <checkin_message>")
        sys.exit(1)
