from __future__ import annotations

from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .models import AiProfile


class VoiceEntryTests(TestCase):
    def setUp(self):
        self.profile = AiProfile.objects.create(
            name="تست صدا",
            base_url="https://api.example.test/v1",
            api_key="local-test-key",
            model="test-model",
            transcription_model="whisper-1",
        )
        self.audio = SimpleUploadedFile("voice.webm", b"fake-audio", content_type="audio/webm")

    def test_transcription_returns_text_without_creating_ledger_records(self):
        with patch("ledger.views.ai.transcribe_audio", return_value="دو تا لباسشویی فروختم"):
            response = self.client.post(reverse("ledger:voice_transcribe"), {"audio": self.audio})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        self.assertIn("لباسشویی", response.json()["text"])

    def test_transcription_requires_active_profile(self):
        self.profile.active = False
        self.profile.save()
        AiProfile.objects.all().update(active=False)
        response = self.client.post(reverse("ledger:voice_transcribe"), {"audio": self.audio})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.json()["ok"])

    def test_transcription_rejects_missing_audio(self):
        response = self.client.post(reverse("ledger:voice_transcribe"), {})
        self.assertEqual(response.status_code, 400)
