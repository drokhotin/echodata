"""Generate local deployment configuration without overwriting existing secrets."""
import argparse
import ipaddress
import os
from pathlib import Path
import re
import secrets


def configure(root, email, bind='127.0.0.1', pacs='', aet='ORTHANC'):
    if not re.fullmatch(r'[A-Za-z0-9._+\-]+@[A-Za-z0-9.\-]+', email):
        raise ValueError('Enter a valid administrator email')
    ipaddress.IPv4Address(bind)
    if not re.fullmatch(r'[A-Za-z0-9._\-]*', pacs) or not re.fullmatch(r'[A-Za-z0-9_\-]{1,16}', aet):
        raise ValueError('Invalid PACS hostname or AE title')
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    directory = root / '.secrets'
    directory.mkdir(mode=0o700, exist_ok=True)
    directory.chmod(0o700)
    for name in ['db_password', 'db_root_password', 'flask_secret', 'bootstrap_admin_password']:
        target = directory / name
        if not target.exists():
            # The directory protects host access; readable bind-mounted files support a nonroot container.
            with target.open('x') as handle:
                handle.write(secrets.token_urlsafe(48) + '\n')
            target.chmod(0o644)
    env = root / '.env'
    if not env.exists():
        with env.open('x') as handle:
            handle.write(f'ADMIN_EMAIL={email.lower()}\nBIND_ADDRESS={bind}\nPORT=8080\n'
                         f'DICOM_SERVER={pacs}\nDICOM_AET={aet}\nDICOM_PORT=4242\nDICOM_CLIENT=ECHODATA\n'
                         'COOKIE_SECURE=false\nENABLE_AI=false\nENABLE_LEGACY_API=false\nTZ=Europe/Moscow\n')
        env.chmod(0o600)
    if os.getenv('HOST_UID') and hasattr(os, 'chown') and os.getuid() == 0:
        for target in [directory, *directory.iterdir(), env]:
            os.chown(target, int(os.environ['HOST_UID']), int(os.environ.get('HOST_GID', os.environ['HOST_UID'])))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--admin-email', required=True)
    parser.add_argument('--bind', default='127.0.0.1')
    parser.add_argument('--pacs', default='')
    parser.add_argument('--aet', default='ORTHANC')
    parser.add_argument('--directory', default='.')
    args = parser.parse_args()
    configure(args.directory, args.admin_email, args.bind, args.pacs, args.aet)
    print('Configuration ready. Existing settings/secrets preserved. Initial password: .secrets/bootstrap_admin_password')
