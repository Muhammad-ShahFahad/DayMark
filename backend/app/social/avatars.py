"""Profile pictures: their URL and turning an upload into a clean JPEG."""

import io

from fastapi import HTTPException, status
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import User, UserAvatar

AVATAR_SIZE = 256
MAX_AVATAR_UPLOAD_BYTES = 5 * 1024 * 1024
# Refuse decompression bombs: a small file that expands to a huge image.
MAX_AVATAR_PIXELS = 40_000_000


def avatar_url(db: Session, user: User) -> str | None:
    """API path of the user's picture; the version changes on every upload,
    so browsers may cache each version for a long time."""
    updated_at = db.scalar(
        select(UserAvatar.updated_at).where(UserAvatar.user_id == user.id)
    )
    if updated_at is None or not user.username:
        return None
    return f"/api/social/people/{user.username}/avatar?v={int(updated_at.timestamp())}"


def process_avatar(content: bytes) -> bytes:
    """Validate an uploaded image and re-encode it as a square JPEG.

    Re-encoding drops EXIF data (such as GPS location) and anything else
    embedded in the original file.
    """
    invalid = HTTPException(
        status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        detail="Upload a JPG, PNG, or WebP image.",
    )
    try:
        with Image.open(io.BytesIO(content)) as image:
            if image.format not in {"JPEG", "PNG", "WEBP"}:
                raise invalid
            if image.width * image.height > MAX_AVATAR_PIXELS:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail="That image is too large. Use one under 40 megapixels.",
                )
            image = ImageOps.exif_transpose(image)
            if image.mode in ("RGBA", "LA", "P"):
                # Put transparent pictures on white rather than black.
                image = image.convert("RGBA")
                background = Image.new("RGB", image.size, (255, 255, 255))
                background.paste(image, mask=image.getchannel("A"))
                image = background
            else:
                image = image.convert("RGB")
            square = ImageOps.fit(
                image, (AVATAR_SIZE, AVATAR_SIZE), Image.Resampling.LANCZOS
            )
            output = io.BytesIO()
            square.save(output, format="JPEG", quality=85, optimize=True)
            return output.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise invalid from exc
