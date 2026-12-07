import io
import re
from PyPDF2 import PdfReader
from PyPDF2.errors import PdfReadError

STOP = {'the', 'and', 'for', 'what', 'does', 'how', 'are', 'with', 'from', 'this', 'that', 'who', 'when', 'where', 'is', 'of', 'in', 'to', 'a', 'an', 'on', 'do', 'can'}

def answer_pdf(data, question):
    try:
        pdf = PdfReader(io.BytesIO(data))
        if pdf.is_encrypted:
            raise ValueError('Encrypted PDFs are not supported.')
        if len(pdf.pages) > 100:
            raise ValueError('The demo supports up to 100 pages.')
        terms = {w for w in re.findall(r'[a-z0-9]+', question.lower()) if len(w) > 2 and w not in STOP}
        if not terms:
            raise ValueError('Please include a specific topic in your question.')
        candidates = []
        for page_number, page in enumerate(pdf.pages, 1):
            text = ' '.join((page.extract_text() or '').split())
            for sentence in re.split(r'(?<=[.!?])\s+', text):
                words = set(re.findall(r'[a-z0-9]+', sentence.lower()))
                overlap = terms & words
                if len(overlap) >= min(2, len(terms)) and len(sentence) <= 1200:
                    candidates.append((len(overlap) / len(terms), page_number, sentence, text))
        if not candidates:
            return {'found': False}
        score, page, quote, original = max(candidates, key=lambda c: c[0])
        if score < 0.5 or quote not in original:
            return {'found': False}
        return {'found': True, 'page': page, 'quote': quote, 'verified': quote in original, 'coverage': round(score * 100)}
    except (PdfReadError, EOFError, OSError) as error:
        raise ValueError('Could not read the PDF. Check that it is a valid, unencrypted PDF file.') from error
