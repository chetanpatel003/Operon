"""Live, 23 Dec: a PDF uploaded in the chat with "summarise this" reached the AI as raw bytes. Uploads are read to
words on the backend (backend/attachments.py), the same on Windows and Mac."""

import io
import zipfile

from backend import attachments


def _pdf(text: str) -> bytes:
    """A one-page PDF holding `text`, built by hand (no PDF writer needed)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for i, o in enumerate(objs, 1):
        offs.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + o + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for o in offs:
        out.write(f"{o:010d} 00000 n \n".encode())
    out.write(f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return out.getvalue()


def test_a_pdf_upload_is_read_as_its_words_not_its_bytes(tmp_path):
    p = tmp_path / "report.pdf"
    p.write_bytes(_pdf("Quarterly revenue grew twelve percent"))
    got = attachments.text_of(p, "report.pdf")
    assert "Quarterly revenue grew twelve percent" in got["text"] and "endobj" not in got["text"]


def test_a_word_file_and_a_text_file_are_read(tmp_path):
    d = tmp_path / "notes.docx"
    with zipfile.ZipFile(d, "w") as z:
        z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/'
                   'main"><w:body><w:p><w:r><w:t>Meeting at noon</w:t></w:r></w:p></w:body></w:document>')
    assert "Meeting at noon" in attachments.text_of(d, "notes.docx")["text"]
    t = tmp_path / "a.csv"
    t.write_text("name,score\nasha,9\n", encoding="utf-8")
    assert "asha,9" in attachments.text_of(t, "a.csv")["text"]


def test_a_file_with_no_words_says_why(tmp_path):
    b = tmp_path / "x.bin"
    b.write_bytes(b"\x00\x01\x02" * 100)
    got = attachments.text_of(b, "x.bin")
    assert got["text"] == "" and got["note"]
    bad = tmp_path / "broken.pdf"
    bad.write_bytes(b"%PDF-1.4 not really")
    assert attachments.text_of(bad, "broken.pdf")["note"]


def test_every_ai_gets_the_images_real_type():
    import base64

    from backend.clients.base import image_mime

    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 20).decode()
    jpg = base64.b64encode(b"\xff\xd8\xff\xe0" + b"0" * 20).decode()
    gif = base64.b64encode(b"GIF89a" + b"0" * 20).decode()
    webp = base64.b64encode(b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"0" * 20).decode()
    assert [image_mime(x) for x in (png, jpg, gif, webp)] == ["image/png", "image/jpeg", "image/gif", "image/webp"]


def test_a_scanned_pdf_goes_as_its_page_pictures(tmp_path):
    from PIL import Image

    p = tmp_path / "scan.pdf"
    Image.new("RGB", (200, 260), "white").save(p, "PDF")  # a page that is only a picture
    got = attachments.text_of(p, "scan.pdf")
    assert got["text"] == "" and len(got["images"]) == 1 and "pictures" in got["note"]


def test_code_json_markdown_and_unknown_text_files_are_read(tmp_path):
    for name, body in (("app.py", "def add(a, b):\n    return a + b\n"), ("cfg.json", '{"debug": true}'),
                       ("README.md", "# Title\nSome notes"), ("main.rs", "fn main() {}")):
        f = tmp_path / name
        f.write_bytes(body.encode("utf-8"))
        assert attachments.text_of(f, name)["text"] == body, name
    old = tmp_path / "old.doc"
    old.write_bytes(b"\xd0\xcf\x11\xe0" + b"\x00" * 50)
    assert ".docx" in attachments.text_of(old, "old.doc")["note"]


def test_a_saved_chat_keeps_the_files_each_message_carried():
    from backend.models import ConversationSaveRequest

    req = ConversationSaveRequest(messages=[{"role": "user", "text": "summarise this",
                                             "files": [{"name": "report.pdf", "kind": "file", "lib_id": "abc"}]}])
    assert req.messages[0].files == [{"name": "report.pdf", "kind": "file", "lib_id": "abc"}]


def test_the_chat_shows_what_was_sent_with_a_message():
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / "frontend" / "app.js").read_text("utf-8")
    assert "function sentFiles(" in js and "{ files: sent }" in js and "files: m.files || []" in js
