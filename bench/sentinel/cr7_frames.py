"""Single bounded CR6 record on an ordered, externally delimited channel."""
from cr6 import MAX_MESSAGE, NONCE, REQUEST, RESPONSE
from signature_provider import SIGNATURE_SIZE

HEADER = len(REQUEST) + 64
MAX_REQUEST = HEADER + MAX_MESSAGE
REPLY_SIZE = HEADER + SIGNATURE_SIZE


def check_payload(payload):
    if type(payload) is not int or not 1 <= payload <= REPLY_SIZE:
        raise ValueError("invalid usable payload")


def receive(kind, size, chunks, payload):
    """Direction and usable chunk size are chosen locally. No partial dispatch."""
    check_payload(payload)
    if type(size) is not int or type(kind) is not bytes:
        raise ValueError("invalid record")
    if not ((kind == REQUEST and HEADER < size <= MAX_REQUEST)
            or (kind == RESPONSE and size == REPLY_SIZE)):
        raise ValueError("invalid length or direction")
    buf = bytearray(size)
    used = 0
    for chunk in chunks:
        if (type(chunk) is not bytes or not 0 < len(chunk) <= payload
                or len(chunk) > size - used):
            raise ValueError("invalid chunk")
        buf[used:used + len(chunk)] = chunk
        used += len(chunk)
    if (used != size or not buf.startswith(kind)
            or not NONCE.fullmatch(buf[len(kind):HEADER])):
        raise ValueError("incomplete or invalid record")
    return bytes(buf)
