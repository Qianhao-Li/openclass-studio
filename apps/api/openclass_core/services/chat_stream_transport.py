"""Send authorized chat results with shared board snapshots and immediate SSE delivery."""

import asyncio
import zlib

from starlette.responses import StreamingResponse
from starlette.types import Message, Send

from openclass_core.models import ChatResponse
from openclass_core.services.course_view_transport import compact_course_payload
from openclass_core.services.json_transport import accepts_gzip


def final_payload(response: ChatResponse, compact: bool) -> dict:
    if not compact:
        return response.model_dump(mode="json")
    # Reuse exactly the scoped view produced by the worker. Never reload the current
    # lesson here: another turn could already have advanced its revision.
    result = response.model_dump(mode="json", exclude={"course_package"})
    result["course_view"] = compact_course_payload(response.course_package)
    return result


class _GzipChatStream(StreamingResponse):
    async def stream_response(self, send: Send) -> None:
        encoder = zlib.compressobj(level=6, wbits=16 + zlib.MAX_WBITS)

        def encode(body: bytes, more: bool) -> bytes:
            # Each yielded block is a complete event, including heartbeats. Flush
            # before asking the worker for another event, even for a single token.
            return encoder.compress(body) + encoder.flush(zlib.Z_SYNC_FLUSH if more else zlib.Z_FINISH)

        async def send_encoded(message: Message) -> None:
            if message["type"] == "http.response.body":
                body = message.get("body", b"")
                more = message.get("more_body", False)
                if len(body) >= 64 * 1024:
                    body = await asyncio.to_thread(encode, body, more)
                else:
                    body = encode(body, more)
                message = {**message, "body": body}
            await send(message)

        await super().stream_response(send_encoded)


def chat_stream_response(events, compact: bool, accept_encoding: str) -> StreamingResponse:
    headers = {
        "Cache-Control": "private, no-store, no-transform",
        "Vary": "X-OpenClass-History-View, Accept-Encoding",
        "X-Accel-Buffering": "no",
    }
    response = StreamingResponse
    if compact and accepts_gzip(accept_encoding):
        headers["Content-Encoding"] = "gzip"
        response = _GzipChatStream
    return response(events, media_type="text/event-stream", headers=headers)
