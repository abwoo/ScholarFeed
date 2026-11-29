"""MIME parsing tests: multipart, HTML->text, attachments, bad input."""
from email.message import EmailMessage

from EmailWorker.mime import html_to_text, parse_email_bytes


def _build_mime():
    msg = EmailMessage()
    msg["From"] = "Google Scholar Alerts <scholaralerts-noreply@google.com>"
    msg["Subject"] = "Scholar Alert - [ EEG ]"
    msg["Message-ID"] = "<mime-test@example.com>"
    msg.set_content("plain text body")
    msg.add_alternative("<html><body><p>html <b>body</b></p></body></html>", subtype="html")
    msg.add_attachment(b"%PDF-fake", maintype="application", subtype="pdf", filename="paper.pdf")
    return msg.as_bytes()


def test_multipart_text_and_html():
    email = parse_email_bytes(_build_mime())
    assert email.from_domain == "google.com"
    assert email.subject == "Scholar Alert - [ EEG ]"
    assert "plain text body" in email.text_body
    assert "html" in email.html_body
    # body_text prefers text/plain when present...
    assert "plain text body" in email.body_text
    # ...while the HTML part is independently convertible to text.
    assert "html body" in html_to_text(email.html_body)


def test_html_to_text_drops_tags():
    assert html_to_text("<p>Hello <b>world</b></p><script>evil()</script>") == "Hello world"


def test_attachment_collected():
    email = parse_email_bytes(_build_mime())
    assert len(email.attachments) == 1
    assert email.attachments[0].filename == "paper.pdf"
    assert email.attachments[0].size_bytes > 0


def test_garbage_bytes_do_not_raise():
    email = parse_email_bytes(b"\x00\xff not an email at all")
    assert isinstance(email.text_body, str)
