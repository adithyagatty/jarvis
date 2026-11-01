"""Attachments remain data, stay scoped to a message, and disclose read limits."""
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

import attachments
import config
from chat_window import ChatWindow


class AttachmentTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)

    def test_long_text_can_be_read_in_sections_only_in_its_request(self):
        path = self.root / "notes.txt"
        path.write_text("A" * 2000 + "important final paragraph", encoding="utf-8")
        items = attachments.prepare([str(path)])
        message = attachments.user_message("Summarize", items)
        self.assertIn("Preview only", message["content"])
        self.assertNotIn("important final paragraph", message["content"])
        with attachments.attachment_context(items):
            self.assertIn("important final paragraph", attachments.read_attachment("1", 1800))
        self.assertIn("not available", attachments.read_attachment("1"))

    def test_file_and_text_are_atomic_when_messages_queue(self):
        with patch.object(config, "SHOW_CHAT_WINDOW", False):
            chat = ChatWindow()
        chat._typed.put(attachments.ChatInput("First", ("one.txt",)))
        chat._typed.put(attachments.ChatInput("Second", ("two.png",)))
        self.assertEqual(chat.take_message().paths, ("one.txt",))
        self.assertEqual(chat.take_message().paths, ("two.png",))
        self.assertIsNone(chat.take_message())

    def test_attachments_are_not_consumed_as_confirmation(self):
        with patch.object(config, "SHOW_CHAT_WINDOW", False):
            chat = ChatWindow()
        chat._typed.put(attachments.ChatInput("Analyze this", ("one.txt",)))
        self.assertEqual(chat.take_typed(), "")
        self.assertEqual(chat.take_message().paths, ("one.txt",))

    def test_images_are_resized_in_memory(self):
        path = self.root / "picture.png"
        Image.new("RGB", (2400, 1200), "blue").save(path)
        items = attachments.prepare([str(path)])
        message = attachments.user_message("", items)
        with Image.open(io.BytesIO(message["images"][0])) as image:
            self.assertEqual(image.size, (1600, 800))
        self.assertIn("Please analyze", message["content"])
        self.assertNotIn(str(path), message["content"])

    def test_unsupported_and_oversized_files_are_rejected(self):
        path = self.root / "file.exe"
        path.write_bytes(b"placeholder")
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            attachments.prepare([str(path)])
        text = self.root / "large.txt"
        text.write_text("hello", encoding="utf-8")
        with patch.object(config, "MAX_ATTACHMENT_MB", 0), self.assertRaisesRegex(ValueError, "exceeds"):
            attachments.prepare([str(text)])

    def test_truncation_is_disclosed(self):
        path = self.root / "long.txt"
        path.write_text("x" * 100, encoding="utf-8")
        with patch.object(config, "ATTACHMENT_MAX_CHARS", 10):
            items = attachments.prepare([str(path)])
            message = attachments.user_message("Read this", items)
        self.assertTrue(items[0].truncated)
        self.assertEqual(len(items[0].text), 10)
        self.assertIn("truncated", message["content"])

    def test_word_and_spreadsheet_contents_are_read_without_opening_apps(self):
        from docx import Document
        from openpyxl import Workbook
        document = Document()
        document.add_paragraph("Project milestone: Friday")
        doc_path = self.root / "project.docx"
        document.save(doc_path)
        book = Workbook()
        book.active.append(["Budget", 250, "=B1*2"])
        sheet_path = self.root / "budget.xlsx"
        book.save(sheet_path)
        book.close()
        items = attachments.prepare([str(doc_path), str(sheet_path)])
        self.assertIn("Project milestone: Friday", items[0].text)
        self.assertIn("Budget | 250 | =B1*2", items[1].text)
        self.assertIn("not recalculated", items[1].text)

    def test_pdf_text_is_extracted(self):
        from pypdf import PdfWriter
        from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
        writer = PdfWriter()
        page = writer.add_blank_page(width=400, height=400)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"):
            DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 20 200 Td (PDF attachment test) Tj ET")
        page[NameObject("/Contents")] = writer._add_object(stream)
        path = self.root / "document.pdf"
        with path.open("wb") as output:
            writer.write(output)
        writer.close()
        self.assertIn("PDF attachment test", attachments.prepare([str(path)])[0].text)


if __name__ == "__main__":
    unittest.main()
