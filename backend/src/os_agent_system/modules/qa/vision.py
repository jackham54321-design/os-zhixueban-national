"""A single bounded raster. No file decoder, URL fetch, metadata or original bytes."""

from __future__ import annotations

import base64
import hashlib
import struct
import zlib
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

VISION_ALLOWANCE = 16_384
MAX_BODY = 64 * 1024


def _chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))


# The same RGB 3:3:2 palette is used for the local preview.
_PALETTE = bytes(
    channel
    for i in range(256)
    for channel in ((i >> 5) * 255 // 7, ((i >> 2) & 7) * 255 // 7, (i & 3) * 85)
)


class Picture(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    width: int = Field(ge=16, le=1280)
    height: int = Field(ge=16, le=1280)
    raster: str = Field(min_length=8, max_length=51000, repr=False, exclude=True)
    _url: str = PrivateAttr()

    @model_validator(mode="after")
    def validate_pixels(self) -> Self:
        size = self.width * self.height
        if size > 1_048_576:
            raise ValueError("image_too_large")
        decoder = zlib.decompressobj()
        try:
            raw = decoder.decompress(base64.b64decode(self.raster, validate=True), size + 1)
        except (ValueError, zlib.error):
            raise ValueError("invalid_pixels") from None
        if len(raw) != size or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
            raise ValueError("invalid_image_size")
        rows = b"".join(b"\0" + raw[i : i + self.width] for i in range(0, size, self.width))
        png = (
            b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", struct.pack(">2I5B", self.width, self.height, 8, 3, 0, 0, 0))
            + _chunk(b"PLTE", _PALETTE)
            + _chunk(b"IDAT", zlib.compress(rows))
            + _chunk(b"IEND", b"")
        )
        self._url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        return self

    def digest(self, message: str) -> str:
        data = f"{self.width}:{self.height}:{self.raster}:{message}".encode()
        return hashlib.sha256(data).hexdigest()

    @property
    def url(self) -> str:
        return self._url
