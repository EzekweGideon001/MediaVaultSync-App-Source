import configparser
import os
import tempfile
import unittest
from unittest import mock

from mediavault import sync


class FakeResponse:
    status = 200

    def read(self):
        return b'{"ok": true}'


class FakeConnection:
    def __init__(self, *_args, **_kwargs):
        self.request_line = None
        self.headers = {}
        self.body = bytearray()

    def putrequest(self, method, path):
        self.request_line = (method, path)

    def putheader(self, name, value):
        self.headers[name] = value

    def endheaders(self):
        pass

    def send(self, data):
        self.body.extend(data)

    def getresponse(self):
        return FakeResponse()

    def close(self):
        pass


class SyncTests(unittest.TestCase):
    def test_classifies_known_media_and_folder_specific_documents(self):
        self.assertEqual(sync.classify_file("photo.JPG"), "IMAGE")
        self.assertEqual(sync.classify_file(os.path.join("mass_schedules", "week.pdf")),
                         "MASS_SCHEDULE")
        self.assertEqual(sync.classify_file("archive.zip"), "FILE")

    def test_sent_log_matches_exact_filename(self):
        with tempfile.TemporaryDirectory() as directory:
            log_path = os.path.join(directory, "sent_files.txt")
            with open(log_path, "w", encoding="utf-8") as sent_log:
                sent_log.write("--- Uploads for Monday ---\n")
                sent_log.write("IMAGE: first.jpg at 10:30 AM\n")
            self.assertTrue(sync.is_file_sent("C:/backup/first.jpg", log_path))
            self.assertFalse(sync.is_file_sent("C:/backup/first.jpg.copy", log_path))

    def test_classifies_additional_media_and_document_extensions(self):
        self.assertEqual(sync.classify_file("clip.gif"), "IMAGE")
        self.assertEqual(sync.classify_file("track.FLAC"), "SONG")
        self.assertEqual(sync.classify_file("sheet.csv"), "DOCUMENT")

    def test_upload_rejects_missing_token(self):
        with tempfile.TemporaryDirectory() as directory:
            file_path = os.path.join(directory, "sample.txt")
            with open(file_path, "wb") as upload_file:
                upload_file.write(b"sample payload")
            config = configparser.ConfigParser()
            config["SETTINGS"] = {"bot_token": "YOUR_BOT_TOKEN_HERE"}
            self.assertFalse(
                sync.send_file_to_telegram(file_path, "-100123", "Alex", config)
            )

    def test_upload_uses_standard_library_multipart_request(self):
        with tempfile.TemporaryDirectory() as directory:
            file_path = os.path.join(directory, "sample.txt")
            with open(file_path, "wb") as upload_file:
                upload_file.write(b"sample payload")
            config = configparser.ConfigParser()
            config["SETTINGS"] = {"bot_token": "123:token"}
            connection = FakeConnection()
            with mock.patch.object(
                sync.http.client, "HTTPSConnection", return_value=connection
            ), mock.patch.object(sync, "log_entry") as log_entry:
                self.assertTrue(
                    sync.send_file_to_telegram(file_path, "-100123", "Alex", config)
                )
            self.assertEqual(
                connection.request_line, ("POST", "/bot123:token/sendDocument")
            )
            self.assertIn(b'name="chat_id"\r\n\r\n-100123', connection.body)
            self.assertIn(b"sample payload", connection.body)
            log_entry.assert_called_once_with(file_path, "Alex")


if __name__ == "__main__":
    unittest.main()
