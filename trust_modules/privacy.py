import csv
import io
import re

PATTERNS = {
    'Email': re.compile(r'\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b'),
    'Phone': re.compile(r'(?<!\w)(?:\+?256|0)[ -]?[37]\d(?:[ -]?\d){7}(?!\w)'),
    'Possible NIN': re.compile(r'\b[A-Z]{2}\d{12}[A-Z0-9]\b', re.I),
}
COLUMN_HINTS = {'Name': ('name',), 'Password field': ('password', 'passwd', 'pwd'), 'Possible NIN': ('nin', 'national_id'), 'Phone': ('phone', 'mobile'), 'Email': ('email',)}


def scan_csv(data):
    text = data.decode('utf-8-sig')
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or len(reader.fieldnames) > 100:
        raise ValueError('CSV must have a header and at most 100 columns.')
    results, count = {}, 0
    for row in reader:
        count += 1
        if count > 10000:
            raise ValueError('CSV exceeds the 10,000-row demo limit.')
        for col, value in row.items():
            if col is None or value is None:
                continue
            matches = {label for label, pattern in PATTERNS.items() if pattern.search(value)}
            if value.strip():
                matches.update(label for label, hints in COLUMN_HINTS.items() if any(h in col.lower() for h in hints))
            for label in matches:
                key = (col, label)
                results[key] = results.get(key, 0) + 1
    return {'rows': count, 'findings': [{'column': c, 'type': t, 'count': n} for (c, t), n in sorted(results.items())]}
