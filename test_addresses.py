"""按系统选择测试地址；历史记录仅在归属明确时兼容。"""
from urllib.parse import urljoin, urlparse

from review_workflow import ValidationError


def http_url(value, label='测试地址', required=False):
    if not isinstance(value, str) or len(value) > 2048:
        raise ValidationError(f'{label}必须是最多2048字的文本')
    value = value.strip()
    if not value and not required:
        return ''
    try:
        parsed = urlparse(value)
        _ = parsed.port
        valid = (parsed.scheme in {'http', 'https'} and parsed.hostname and
                 not parsed.username and not parsed.password and
                 not any(c.isspace() or ord(c) < 32 for c in value) and '\\' not in value)
    except ValueError:
        valid = False
    if not valid:
        raise ValidationError(f'{label}必须为完整 HTTP/HTTPS 地址，不能包含账号口令、空白或无效端口')
    return value


def page_entry(value):
    if not isinstance(value, str) or len(value) > 2048:
        raise ValidationError('起始页面请填写相对路径，最多2048字')
    value = value.strip()
    if not value:
        return ''
    try:
        parsed = urlparse(value)
    except ValueError:
        raise ValidationError('起始页面地址格式无效')
    if not parsed.scheme and not parsed.netloc and not value.startswith('//') and '\\' not in value and not any(c.isspace() or ord(c) < 32 for c in value):
        return value
    return http_url(value, '起始页面', required=True)


def release_targets(release, system_ids):
    # 新版本即使地址留空，也不在执行时读取可变的系统默认值。
    if isinstance(release.get('target_urls'), dict):
        return {sid: release['target_urls'].get(sid, '') for sid in system_ids}
    legacy = release.get('target_url', '')
    return {sid: legacy if len(system_ids) == 1 else '' for sid in system_ids}


def resolve_entry(base, entry):
    base = http_url(base, required=True)
    entry = page_entry(entry)
    # 兼容旧配置：原完整起始地址由计划中的系统测试地址覆盖。
    return http_url(urljoin(base, entry) if not urlparse(entry).scheme else base, required=True)
