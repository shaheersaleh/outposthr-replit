import unittest

from app.routers.users import detect_profile_photo_content_type


class ProfilePhotoValidationTests(unittest.TestCase):
    def test_detects_supported_profile_photo_signatures(self) -> None:
        self.assertEqual(
            detect_profile_photo_content_type(b"\xff\xd8\xff\xe0jpeg"),
            "image/jpeg",
        )
        self.assertEqual(
            detect_profile_photo_content_type(b"\x89PNG\r\n\x1a\npng"),
            "image/png",
        )
        self.assertEqual(
            detect_profile_photo_content_type(b"RIFF\x04\x00\x00\x00WEBPdata"),
            "image/webp",
        )

    def test_rejects_extension_only_or_unknown_content(self) -> None:
        self.assertIsNone(
            detect_profile_photo_content_type(b"not really a photo.jpg")
        )
