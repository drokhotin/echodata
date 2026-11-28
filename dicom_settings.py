"""Validation for the administrator's persistent PACS connection settings."""
import ipaddress
import re

KEYS = ('dicom_server', 'dicom_port', 'dicom_aet', 'dicom_client')


def validate_connection(values):
    host = values.get('dicom_server', '').strip()
    try:
        ipaddress.ip_address(host)
    except ValueError:
        labels = host.rstrip('.').split('.')
        if len(host) > 253 or not all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', label) for label in labels):
            raise ValueError('Укажите IP-адрес или имя сервера без http:// и пути.')
    try:
        port = int(values.get('dicom_port', ''))
        if not 1 <= port <= 65535:
            raise ValueError()
    except (ValueError, TypeError):
        raise ValueError('Порт должен быть целым числом от 1 до 65535.')
    result = {'dicom_server': host, 'dicom_port': port}
    for key in ('dicom_aet', 'dicom_client'):
        title = values.get(key, '').strip()
        if not 1 <= len(title) <= 16 or any(ord(c) < 32 or ord(c) > 126 or c == '\\' for c in title):
            raise ValueError('AE Title: от 1 до 16 латинских символов, без обратной косой черты.')
        result[key] = title
    return result
