"""Short JSONL frames for large Codex requests and trace events on Docker attach."""

import json

CHUNK = 6000
MAX_MESSAGE = 64 << 20


def frames(message):
    # ASCII JSON makes offsets stable even when the original prompt used Unicode.
    payload = json.dumps(message, ensure_ascii=True, separators=(",", ":"))
    if len(payload) <= CHUNK:
        yield payload + "\n"
        return
    if len(payload) > MAX_MESSAGE:
        raise ValueError("Relay message exceeds 64 MiB")
    for offset in range(0, len(payload), CHUNK):
        piece = payload[offset : offset + CHUNK]
        yield json.dumps(dict(fragment=piece, offset=offset, total=len(payload))) + "\n"


class Decoder:
    def __init__(self):
        self.payload = bytearray()

    def accept(self, line):
        try:
            message = json.loads(line)
        except ValueError as exc:
            # Docker client notices can share stderr. A broken application message
            # needs an immediate error so the guest never waits for a lost reply.
            if self.payload or line.lstrip().startswith(b"{"):
                raise ValueError("Malformed Docker relay message") from exc
            return {"diagnostic": line[:500].decode(errors="replace")}
        if "fragment" not in message:
            if self.payload:
                raise ValueError("Interrupted Docker relay message")
            return message
        total = message["total"]
        piece = message["fragment"].encode("ascii")
        if (
            message["offset"] != len(self.payload)
            or not 0 < len(piece) <= CHUNK
            or not len(self.payload) + len(piece) <= total <= MAX_MESSAGE
        ):
            raise ValueError("Invalid Docker relay fragment length or offset")
        self.payload.extend(piece)
        if len(self.payload) == total:
            value = json.loads(self.payload)
            self.payload.clear()
            return value
        return None

    def finish(self):
        if self.payload:
            raise ValueError("Incomplete Docker relay message")
