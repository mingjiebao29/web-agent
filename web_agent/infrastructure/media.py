"""Validated local images, thumbnails and bounded vision payloads."""
import base64
import io
import json
import warnings
from PIL import Image, ImageOps, UnidentifiedImageError
from ..domain import UserError
from .file_io import atomic_write


def image_data(data, edge):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as source:
                if source.format not in ('PNG', 'JPEG', 'WEBP'):
                    raise UserError('invalidImage')
                if source.width * source.height > 40_000_000:
                    raise UserError('invalidImage')
                source.load()
                mime = Image.MIME[source.format]
                size = source.size
                image = ImageOps.exif_transpose(source).convert('RGBA')
                background = Image.new('RGB', image.size, 'white')
                background.paste(image, mask=image.getchannel('A'))
                background.thumbnail((edge, edge))
                output = io.BytesIO()
                background.save(output, 'JPEG', quality=85)
                return mime, size, 'data:image/jpeg;base64,' + base64.b64encode(output.getvalue()).decode('ascii')
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise UserError('invalidImage') from error


class MediaStore:
    def __init__(self, root):
        self.root = root

    def ingest(self, identity, name, data, sha):
        if (self.root / (identity+'.image.json')).exists():return self.get(identity)
        mime, size, thumbnail = image_data(data, 256)
        record = {'id':identity, 'name':name, 'sha256':sha,
                  'metadata':{'kind':'image', 'format':'.'+('jpg' if mime=='image/jpeg' else mime.split('/')[1]),
                              'mime_type':mime, 'width':size[0], 'height':size[1], 'bytes':len(data), 'thumbnail':thumbnail}}
        atomic_write(self.root / (identity+'.original'), data)
        atomic_write(self.root / (identity+'.image.json'), json.dumps(record, ensure_ascii=False).encode())
        return record

    def get(self, identity):
        return json.loads((self.root / (identity+'.image.json')).read_text(encoding='utf-8'))

    def content(self, identity):
        record = self.get(identity)
        _, _, url = image_data((self.root / (identity+'.original')).read_bytes(), 2048)
        return {'type':'image_url', 'image_url':{'url':url}}, record


def diagnostic_data(value):
    if isinstance(value, dict):return {k:diagnostic_data(v) for k,v in value.items()}
    if isinstance(value, list):return [diagnostic_data(v) for v in value]
    if isinstance(value, str) and value.startswith('data:image/'):
        return '[image data omitted]'
    return value
