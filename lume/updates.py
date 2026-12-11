"""Read the latest public LumeReader release from GitHub."""
from dataclasses import dataclass
from http.client import HTTPException
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


REPOSITORY = 'jiuduweiliangeer/LumeReader'
RELEASES = f'https://github.com/{REPOSITORY}/releases'


def version_number(version):
    match = re.fullmatch(r'v?([0-9]+)\.([0-9]+)\.([0-9]+)', version)
    if not match:
        raise ValueError('无法识别发布版本号。')
    return tuple(map(int, match.groups()))


@dataclass(frozen=True)
class Release:
    tag: str
    notes: str
    installer_url: str = ''

    @property
    def page_url(self):
        return f'{RELEASES}/tag/{self.tag}'

    def newer_than(self, installed):
        return version_number(self.tag) > version_number(installed)


def parse_release(data):
    if not isinstance(data, dict) or data.get('draft') or data.get('prerelease'):
        raise ValueError('未找到正式发布的版本。')
    tag = data.get('tag_name')
    if not isinstance(tag, str):
        raise ValueError('发布信息缺少版本号。')
    version_number(tag)
    installer = ''
    for asset in data.get('assets') or []:
        name = asset.get('name', '')
        expected = f'LumeReader-{tag.lstrip("v")}-Setup-x64.exe'
        if name.casefold() == expected.casefold():
            url = f'{RELEASES}/download/{tag}/{quote(name)}'
            if asset.get('browser_download_url') == url:
                installer = url
                break
    return Release(tag, (data.get('body') or '').strip(), installer)


def fetch_latest_release():
    request = Request(f'https://api.github.com/repos/{REPOSITORY}/releases/latest', headers={
        'Accept': 'application/vnd.github+json',
        'User-Agent': 'LumeReader-Update-Check',
    })
    try:
        with urlopen(request, timeout=8) as response:
            data = json.load(response)
        return parse_release(data)
    except HTTPError as exc:
        if exc.code in (403, 429):
            raise ValueError('GitHub 暂时限制访问，请稍后重试。') from exc
        if exc.code == 404:
            raise ValueError('未找到公开的正式版本。') from exc
        raise ValueError(f'GitHub 返回 HTTP {exc.code}，请稍后重试。') from exc
    except (URLError, OSError, HTTPException) as exc:
        raise ValueError('无法连接 GitHub，请检查网络后重试。') from exc
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError('无法读取 GitHub 的发布信息，请稍后重试。') from None
