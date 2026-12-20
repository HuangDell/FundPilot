"""飞书官方 SDK 长连接适配器，SDK 作为可选依赖延迟加载。"""

import json
import logging
import threading
from collections.abc import Callable
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from fundpilot.ai.daily import DailyInsightService
from fundpilot.notifications.commands import ReadOnlyCommands, clean_text
from fundpilot.notifications.config import FeishuSecrets
from fundpilot.notifications.daily import DailyPublisher
from fundpilot.notifications.inbox import Inbox, IncomingMessage

LOGGER = logging.getLogger(__name__)


def parse_message(data: dict[str, Any], app_id: str, bot_id: str) -> IncomingMessage | None:
    """拒绝其他应用、机器人自身、非文本消息和未 @ 本机器人的群消息。"""
    try:
        header, event = data["header"], data["event"]
        if header.get("app_id") != app_id:
            return None
        sender, message = event["sender"], event["message"]
        sender_id = sender["sender_id"]["open_id"]
        if sender.get("sender_type") != "user" or sender_id == bot_id:
            return None
        if message.get("message_type") != "text":
            return None
        mentions = tuple(
            item["key"]
            for item in message.get("mentions", []) or []
            if item.get("id", {}).get("open_id") == bot_id
        )
        if message.get("chat_type") == "group" and not mentions:
            return None
        if message.get("chat_type") not in {"group", "p2p"}:
            return None
        content = json.loads(message["content"])
        text = content.get("text")
        if not isinstance(text, str):
            return None
        text = clean_text(text, mentions)
        identifiers = (message["message_id"], sender_id, message["chat_id"])
        if not all(isinstance(item, str) and item for item in identifiers) or not text:
            return None
        return IncomingMessage(*identifiers, text)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


class SafeSDKLog(logging.Handler):
    """SDK 原日志可能包含带令牌的连接 URL，仅记录固定状态。"""

    def emit(self, record: logging.LogRecord) -> None:
        text = record.getMessage()
        if "disconnected to" in text:
            LOGGER.warning("飞书长连接已断开，等待重连")
        elif "connected to" in text:
            LOGGER.info("飞书长连接已建立")
        elif record.levelno >= logging.WARNING:
            LOGGER.warning("飞书 SDK 连接或事件处理异常，请检查后台配置和网络")


def run_worker(
    inbox: Inbox,
    commands: ReadOnlyCommands,
    reply: Callable[[str, str], None],
    stop: threading.Event,
    publish: Callable[[], None] | None = None,
) -> None:
    """单 worker 有界重试，回调不执行网络操作。"""
    while not stop.is_set():
        try:
            if publish is not None:
                try:
                    publish()
                except Exception:
                    LOGGER.warning("飞书日报检查失败，等待下次检查")
            row = inbox.take()
            if row is None:
                stop.wait(0.5)
                continue
            message_id = str(row["message_id"])
            try:
                response = (
                    str(row["response"])
                    if row["response"]
                    else commands.execute(str(row["command"]))
                )
                inbox.response(message_id, response)
                reply(message_id, response)
            except Exception:
                LOGGER.warning("飞书回复失败，将按有限次数重试")
                inbox.finish(message_id, False)
            else:
                inbox.finish(message_id, True)
                LOGGER.info("已完成一条只读命令回复")
        except Exception:
            LOGGER.error("消息队列处理失败，将稍后重试")
            stop.wait(5)


def connect(
    secrets: FeishuSecrets,
    inbox: Inbox,
    commands: ReadOnlyCommands,
    daily_chat_id: str | None = None,
    daily_ai: DailyInsightService | None = None,
) -> None:
    """启动官方长连接，群聊和私聊使用相同命令。"""
    import lark_oapi as lark  # type: ignore[import-untyped]
    from lark_oapi.api.im.v1 import (  # type: ignore[import-untyped]
        CreateMessageRequest,
        CreateMessageRequestBody,
        ReplyMessageRequest,
        ReplyMessageRequestBody,
    )

    sdk_logger = logging.getLogger("Lark")
    sdk_logger.handlers = [SafeSDKLog()]
    sdk_logger.propagate = False
    client = (
        lark.Client.builder()
        .app_id(secrets.app_id)
        .app_secret(secrets.app_secret.get_secret_value())
        .timeout(15)
        .log_level(lark.LogLevel.INFO)
        .build()
    )

    def reply(message_id: str, text: str) -> None:
        request = (
            ReplyMessageRequest.builder()
            .message_id(message_id)
            .request_body(
                ReplyMessageRequestBody.builder()
                .msg_type("text")
                .content(json.dumps({"text": text}, ensure_ascii=False))
                .uuid(str(uuid5(NAMESPACE_URL, "fundpilot/feishu/" + message_id)))
                .build()
            )
            .build()
        )
        response = client.im.v1.message.reply(request)
        if not response.success():
            LOGGER.warning("飞书回复接口错误，code=%s", response.code)
            raise RuntimeError("message reply rejected")

    def send(chat_id: str, text: str, key: str) -> None:
        request = (
            CreateMessageRequest.builder()
            .receive_id_type("chat_id")
            .request_body(
                CreateMessageRequestBody.builder()
                .receive_id(chat_id)
                .msg_type("text")
                .content(json.dumps({"text": text}, ensure_ascii=False))
                .uuid(key)
                .build()
            )
            .build()
        )
        response = client.im.v1.message.create(request)
        if not response.success():
            LOGGER.warning("飞书日报接口错误，code=%s", response.code)
            raise RuntimeError("daily message rejected")

    def receive(event: Any) -> None:
        data = json.loads(lark.JSON.marshal(event))
        message = parse_message(data, secrets.app_id, secrets.bot_open_id)
        if message is not None:
            # 抛出持久化错误，让 SDK 返回失败，飞书可重投。不要仅写日志后吞掉。
            inbox.enqueue(message)

    handler = (
        lark.EventDispatcherHandler.builder("", "")
        .register_p2_im_message_receive_v1(receive)
        .build()
    )
    stop = threading.Event()
    publish = (
        DailyPublisher(inbox, commands.config, daily_chat_id, send, daily_ai)
        if daily_chat_id
        else None
    )
    worker = threading.Thread(
        target=run_worker,
        args=(inbox, commands, reply, stop, publish),
        name="feishu-worker",
        daemon=True,
    )
    worker.start()
    try:
        lark.ws.Client(
            secrets.app_id,
            secrets.app_secret.get_secret_value(),
            event_handler=handler,
            log_level=lark.LogLevel.INFO,
        ).start()
    finally:
        stop.set()
        worker.join(timeout=20)
