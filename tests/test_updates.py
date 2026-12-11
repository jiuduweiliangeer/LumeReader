import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lume.updates import RELEASES, Release, parse_release


def test_select_installer_from_release_assets():
    tag = 'v1.10.0'
    name = 'LumeReader-1.10.0-Setup-x64.exe'
    url = f'{RELEASES}/download/{tag}/{name}'
    release = parse_release({'tag_name': tag, 'body': '## 更新说明',
                             'assets': [{'name': name, 'browser_download_url': url}]})
    assert release == Release(tag, '## 更新说明', url)
    assert release.newer_than('1.9.9')
    assert not release.newer_than('1.10.0')
    assert not release.newer_than('2.0.0')


def test_release_page_is_available_without_installer():
    release = parse_release({'tag_name': 'v1.2.0', 'assets': [
        {'name': 'LumeReader-1.2.0-Setup-x64.exe', 'browser_download_url': 'https://example.com/setup.exe'}]})
    assert not release.installer_url
    assert release.page_url == RELEASES + '/tag/v1.2.0'


@pytest.mark.parametrize('data', [{'tag_name': 'nightly'}, {'tag_name': 'v1.3.0', 'prerelease': True}])
def test_unusable_releases(data):
    with pytest.raises(ValueError):
        parse_release(data)
