from __future__ import annotations

import zlib


def hashed_char_ngrams(
    text: str,
    *,
    ngram_range: tuple[int, int] = (1, 3),
    feature_dim: int = 131_072,
) -> tuple[int, ...]:
    if feature_dim <= 0 or feature_dim & (feature_dim - 1):
        raise ValueError("feature_dim must be a positive power of two")
    if ngram_range[0] < 1 or ngram_range[1] < ngram_range[0]:
        raise ValueError("invalid ngram_range")

    normalized = "".join(text.split())
    if not normalized:
        return ()
    mask = feature_dim - 1
    buckets: set[int] = set()
    crc32 = zlib.crc32
    for size in range(ngram_range[0], ngram_range[1] + 1):
        if len(normalized) < size:
            continue
        for index in range(len(normalized) - size + 1):
            token = normalized[index : index + size].encode("utf-8")
            buckets.add(crc32(token) & mask)
    return tuple(buckets)
