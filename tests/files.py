"""Small real files for attachment tests, built without extra libraries."""
import io
import zipfile


def docx_bytes(text='Intake brief'):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr('word/document.xml', f'<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                                        f'<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>')
    return buf.getvalue()


def xlsx_bytes():
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.append(['Phase', 'Resource', 'Hours'])
    wb.active.append(['Set-up', 'Data Manager', 32])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def pdf_bytes():
    return (b'%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\n'
            b'trailer<</Root 1 0 R>>\n%%EOF\n')
