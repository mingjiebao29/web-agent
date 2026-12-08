"""Sanitized Markdown rendering extracted from chat_ui.py."""

import html
import re
import secrets
from html.parser import HTMLParser
from urllib.parse import urlsplit

from ..domain import UserError

import bleach
import mistune


TAGS = frozenset({"a", "blockquote", "br", "code", "del", "em", "h1", "h2", "h3", "h4", "h5", "h6",
                  "hr", "li", "ol", "p", "pre", "strong", "table", "tbody", "td", "th", "thead", "tr", "ul"})


class SourceLinks(HTMLParser):
    def __init__(self, urls):
        super().__init__(convert_charrefs=False)
        self.urls, self.output, self.anchors = urls, [], []

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            allowed = dict(attrs).get('href') in self.urls
            self.anchors.append(allowed)
            if not allowed:
                return
        self.output.append(self.get_starttag_text())

    def handle_endtag(self, tag):
        if tag != 'a' or self.anchors and self.anchors.pop():
            self.output.append('</' + tag + '>')

    def handle_data(self, data): self.output.append(data)
    def handle_entityref(self, name): self.output.append('&' + name + ';')
    def handle_charref(self, name): self.output.append('&#' + name + ';')


def citation_sources(sources):
    if not isinstance(sources, list) or len(sources) > 128:
        raise UserError('invalidMarkdown')
    result = {}
    for item in sources:
        if not isinstance(item, dict) or not re.fullmatch(r'[WS][1-9][0-9]{0,2}', str(item.get('id', ''))):
            raise UserError('invalidMarkdown')
        url = item.get('url')
        if item['id'].startswith('S'):
            if not isinstance(url,str) or not re.fullmatch(r'#turn-[1-9][0-9]*-source-'+item['id'],url) or item['id'] in result:
                raise UserError('invalidMarkdown')
            result[item['id']]=url
            continue
        try:
            parsed = urlsplit(url) if isinstance(url, str) else None
            valid = (parsed is not None and parsed.scheme in ('http', 'https') and parsed.hostname
                     and not parsed.username and not parsed.password and len(url) <= 2000
                     and not any(ord(c) < 33 or c in '<>\\' for c in url))
        except ValueError:
            valid = False
        if not valid or item['id'] in result:
            raise UserError('invalidMarkdown')
        result[item['id']] = url
    return result


def render_markdown(source: str, sources=None) -> str:
    citations = citation_sources(sources) if sources is not None else None
    if citations is not None:
        def cite(match):
            if match.group(1):
                return match.group()
            identity = match.group(2)
            return f'[{identity}](<{citations[identity]}>)' if identity in citations else ''
        source = re.sub(r'(```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]+`)|\[([WS][1-9][0-9]{0,2})\]', cite, source)
    # Protect whole expressions so Markdown cannot consume TeX backslashes,
    # subscripts, alignment rows, or asterisks. Code samples stay as code.
    nonce = secrets.token_hex(12)
    expressions = {}
    pattern = re.compile(r"(?P<code>```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]+`)|"
                         r"(?P<math>\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|\$(?!\s)[^$\n]*?\S\$)")
    def protect(match):
        if match.group("code") is not None:
            return match.group()
        value = match.group("math")
        marker = f"TEX{nonce}{len(expressions)}END"
        expressions[marker] = html.escape(value, quote=False)
        return f"\n\n{marker}\n\n" if value.startswith(("$$", r"\[")) else marker
    source = pattern.sub(protect, source)
    markdown = mistune.create_markdown(escape=True, plugins=["table", "strikethrough", "url"])
    rendered = bleach.clean(markdown(source), tags=TAGS,
                            attributes={"a": ["href", "title"], "th": ["align"], "td": ["align"]},
                            protocols=["http", "https", "mailto"], strip=True)
    for marker, expression in expressions.items():
        rendered = rendered.replace(marker, expression)
    if citations is not None:
        links = SourceLinks(set(citations.values()))
        links.feed(rendered)
        rendered = ''.join(links.output)
    return rendered
