"""Tavily Basic search only: bounded JSON, no URL fetching or generated answers."""

import http.client
import json
import socket
from urllib.parse import urlsplit

from ..domain import ToolError


def safe_url(value):
    if not isinstance(value, str) or len(value) > 1500 or any(ord(c) < 33 or c in '<>\\' for c in value):
        return False
    try:
        url = urlsplit(value)
        return url.scheme in ('http', 'https') and bool(url.hostname) and not url.username and not url.password
    except ValueError:
        return False


class TavilySearch:
    def __init__(self, api_key, *, timeout=8.0, endpoint='https://api.tavily.com/search'):
        self._api_key, self.timeout, self.endpoint = api_key, timeout, endpoint

    @staticmethod
    def parse(payload, limit):
        if not isinstance(payload, dict) or not isinstance(payload.get('results'), list):
            raise ToolError('invalid_response', 'Search returned an invalid response.')
        results, seen = [], set()
        for item in payload['results']:
            if not isinstance(item, dict) or not safe_url(item.get('url')):
                continue
            url = item['url']
            if url in seen or not isinstance(item.get('title'), str) or not isinstance(item.get('content'), str):
                continue
            seen.add(url)
            results.append({'title': item['title'][:240], 'url': url, 'snippet': item['content'][:1000]})
            if len(results) == limit:
                break
        return results

    def search(self, query, max_results, token):
        if not self._api_key:
            raise ToolError('not_configured', 'Web search is not configured.')
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 400 or type(max_results) is not int or not 1 <= max_results <= 5:
            raise ToolError('invalid_arguments', 'Invalid search query or result limit.')
        url = urlsplit(self.endpoint)
        connection = (http.client.HTTPSConnection if url.scheme == 'https' else http.client.HTTPConnection)(
            url.hostname, url.port, timeout=self.timeout)
        transport = [None]

        def abort():
            sock = connection.sock or transport[0]
            if sock:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            connection.close()

        remove = token.register(abort)
        try:
            token.check()
            connection.connect()
            transport[0] = connection.sock
            token.check()
            payload = {'query': query.strip(), 'max_results': max_results, 'search_depth': 'basic',
                       'auto_parameters': False, 'include_answer': False, 'include_raw_content': False,
                       'include_images': False}
            connection.request('POST', url.path or '/search', json.dumps(payload).encode(),
                               {'Authorization': 'Bearer ' + self._api_key, 'Content-Type': 'application/json'})
            token.check()
            response = connection.getresponse()
            token.check()
            if response.status != 200:
                code = 'unauthorized' if response.status in (401, 403) else 'rate_limit' if response.status == 429 else 'service_unavailable'
                raise ToolError(code, 'Search service could not complete this request.')
            body = response.read(1024 * 1024 + 1)
            token.check()
            if len(body) > 1024 * 1024:
                raise ToolError('invalid_response', 'Search response exceeds its size limit.')
            return self.parse(json.loads(body), max_results)
        except (TimeoutError, socket.timeout):
            token.check()
            raise ToolError('timeout', 'Search service timed out.') from None
        except (OSError, http.client.HTTPException):
            token.check()
            raise ToolError('service_unavailable', 'Search service is unavailable.') from None
        except (ValueError, UnicodeError):
            raise ToolError('invalid_response', 'Search returned invalid JSON.') from None
        finally:
            remove()
            connection.close()
