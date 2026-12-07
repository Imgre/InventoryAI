from math import cos, pi, sqrt
from statistics import median

from PIL import Image, ImageOps

SIZE = 32
LOW_FREQUENCIES = 8
SIMILAR_DISTANCE = 6
COSINES = [
    [
        cos(pi * (position + 0.5) * frequency / SIZE)
        * (1 if frequency else 1 / sqrt(2))
        for position in range(SIZE)
    ]
    for frequency in range(LOW_FREQUENCIES)
]


def perceptual_hash(image: Image.Image) -> str:
    gray = ImageOps.exif_transpose(image).convert("L")
    pixels = list(gray.resize((SIZE, SIZE), Image.Resampling.LANCZOS).tobytes())
    horizontal = [
        [
            sum(pixel * weight for pixel, weight in zip(pixels[y : y + SIZE], weights))
            for weights in COSINES
        ]
        for y in range(0, SIZE * SIZE, SIZE)
    ]
    coefficients = [
        round(sum(row[x] * weight for row, weight in zip(horizontal, weights)), 6)
        for weights in COSINES
        for x in range(LOW_FREQUENCIES)
    ][1:]  # The DC coefficient measures average brightness.
    threshold = median(coefficients)
    return f"{int(''.join('1' if value > threshold else '0' for value in coefficients), 2):016x}"
