"""email_.py — EML files, with attachments rendered by the other renderers.
(The underscore avoids clashing with Python's built-in `email` module.)

Everything that would normally be random is fixed: Message-ID comes from the
doc_id and MIME boundaries are named after the doc, so reruns are identical.
"""

from email import policy
from email.message import EmailMessage

from corpusgen.models import DocSpec
from corpusgen.render.base import RenderContext, renderer, text_lines

MIME = {
    "pdf": ("application", "pdf"),
    "docx": ("application", "vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "xlsx": ("application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "csv": ("text", "csv"),
}


@renderer("eml")
def render_eml(doc: DocSpec, ctx: RenderContext) -> bytes:
    from corpusgen.render.base import render_doc

    msg = EmailMessage(policy=policy.SMTP)
    for header in ("From", "To", "Subject", "Date"):
        if header in doc.meta:
            msg[header] = doc.meta[header]
    msg["Message-ID"] = f"<{doc.doc_id}@northwind-meridian.example>"
    msg.set_content("\n".join(text_lines(doc)))

    for att_id in doc.attachment_ids:
        att = ctx.docs_by_id[att_id]
        data = render_doc(att, ctx)
        ext = att.path.rsplit(".", 1)[-1]
        maintype, subtype = MIME.get(ext, ("application", "octet-stream"))
        msg.add_attachment(data, maintype=maintype, subtype=subtype,
                           filename=f"{att.template}_{att.doc_id[-4:]}.{ext}")

    for i, part in enumerate(msg.walk()):
        if part.is_multipart():
            part.set_boundary(f"=={doc.doc_id}_part{i}==")
    return msg.as_bytes()
