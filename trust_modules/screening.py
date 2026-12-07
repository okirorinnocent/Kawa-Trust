import io
import wave
from PIL import Image, ImageStat, UnidentifiedImageError
from PyPDF2 import PdfReader
from PyPDF2.errors import PdfReadError


def screen(filename, data):
    """Return illustrative indicators, not a forensic or authenticity finding."""
    suffix = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    reasons = []
    score = 20
    if suffix in {'jpg', 'jpeg', 'png', 'webp'}:
        Image.MAX_IMAGE_PIXELS = 20_000_000
        try:
            with Image.open(io.BytesIO(data)) as image:
                if image.format not in {'JPEG', 'PNG', 'WEBP'}:
                    raise ValueError('The file contents do not match a supported image format.')
                image.verify()
            with Image.open(io.BytesIO(data)) as image:
                image.thumbnail((1024, 1024))
                if not image.getexif():
                    reasons.append('No EXIF metadata was found; metadata can be removed by normal sharing.')
                    score += 15
                else:
                    reasons.append('EXIF metadata is present; its presence does not establish authenticity.')
                if image.width < 320 or image.height < 320:
                    reasons.append('Small image dimensions limit visual inspection.')
                    score += 15
                if image.format == 'JPEG':
                    reasons.append('JPEG compression is present; compression alone is not evidence of manipulation.')
                gray = image.convert('L')
                if ImageStat.Stat(gray).stddev[0] < 12:
                    reasons.append('Low brightness variation may make visual review difficult.')
                    score += 10
                reasons.append('Lighting, edge consistency and manipulation have not been forensically verified.')
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
            raise ValueError('Could not read the image. Check that it is a valid, supported image file.') from error
    elif suffix == 'wav':
        try:
            with wave.open(io.BytesIO(data), 'rb') as audio:
                duration = audio.getnframes() / max(audio.getframerate(), 1)
                reasons.append(f'WAV duration: {duration:.1f} seconds; {audio.getnchannels()} channel(s).')
                if duration < 2:
                    reasons.append('Short audio limits meaningful review.')
                    score += 20
                if audio.getframerate() < 16000:
                    reasons.append('Low sample rate limits acoustic detail.')
                    score += 15
                if audio.getsampwidth() == 2 and audio.getnframes() <= audio.getframerate() * 300:
                    import numpy as np
                    import librosa
                    samples = np.frombuffer(audio.readframes(audio.getnframes()), dtype='<i2').astype(np.float32) / 32768.0
                    if samples.size:
                        rms = float(np.sqrt(np.mean(samples ** 2)))
                        clipping = float(np.mean(np.abs(samples) > 0.99))
                        crossings = float(librosa.zero_crossings(samples, pad=False).mean())
                        reasons.append(f'Audio level: RMS {rms:.3f}; clipped samples: {clipping * 100:.2f}%; zero-crossing rate: {crossings:.3f}.')
                        if clipping > 0.01:
                            reasons.append('Clipping may reduce audio quality; it does not prove manipulation.')
                            score += 10
                        if rms < 0.01:
                            reasons.append('Very low signal level can make review difficult.')
                            score += 10
                else:
                    reasons.append('Detailed audio statistics are available only for 16-bit WAV files up to five minutes.')
                reasons.append('No voice-cloning or speaker-authenticity model is included.')
        except (wave.Error, EOFError, OSError, ZeroDivisionError) as error:
            raise ValueError('Could not read the WAV file. Check that it is a valid WAV audio file.') from error
    elif suffix == 'pdf':
        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise ValueError('Encrypted PDFs are not supported.')
            if len(reader.pages) > 100:
                raise ValueError('The demo supports PDF files up to 100 pages.')
            reasons.append(f'PDF contains {len(reader.pages)} page(s).')
            if not reader.metadata:
                reasons.append('Document metadata is absent; this is not proof of tampering.')
                score += 15
            reasons.append('Digital signatures and document tampering are not verified.')
        except (PdfReadError, EOFError, OSError) as error:
            raise ValueError('Could not read the PDF. Check that it is a valid, unencrypted PDF file.') from error
    else:
        raise ValueError('Use a JPG, PNG, WEBP, WAV or PDF file.')
    score = min(score, 100)
    label = 'High Risk - review manually' if score >= 60 else 'Review manually'
    return {'score': score, 'reasons': reasons, 'label': label, 'file': filename}
