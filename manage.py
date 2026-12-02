"""Explicit, repeatable administration; never runs at module import."""
import argparse
import getpass
import os
from datetime import datetime


def models(module):
    return [value for value in vars(module).values() if isinstance(value, type)
            and issubclass(value, module.Model) and value is not module.Model
            and value.__module__ == module.__name__]


def create_user(e, email, password, admin=False):
    email = email.strip().lower()
    if '@' not in email or not 12 <= len(password) <= 1024:
        raise ValueError('Use a valid email and a password of 12–1024 characters')
    if e.Doctor.select().where(e.fn.LOWER(e.Doctor.email) == email).exists():
        raise ValueError('User already exists; use reset-password to change credentials')
    user = e.Doctor.create(email=email, passwordhash=e.hash_password(password), name='Администратор' if admin else '',
        surname='', profession='врач', specialty='', signature='', ward='', phone='', active=1,
        privileges='admin' if admin else 'physician')
    e.Config.create(author=user, head='', footer='', default=not e.Config.select().where(e.Config.default == True).exists())
    return user


def init_db(e):
    e.db.connect(reuse_if_open=True)
    e.db.create_tables(models(e), safe=True)
    email = os.getenv('ADMIN_EMAIL', '').strip().lower()
    if email and not e.Doctor.select().where(e.fn.LOWER(e.Doctor.email) == email).exists():
        with e.db.atomic():
            create_user(e, email, e.secret('BOOTSTRAP_ADMIN_PASSWORD'), admin=True)
    # Existing accounts, password hashes, clinical records and tables are never replaced.
    from seed_defaults import install_defaults
    install_defaults(e)
    e.migrate_patient_summaries()
    e.PrefillDraft.delete().where(e.PrefillDraft.created < datetime.now()-e.tdelta(hours=1)).execute()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['init-db', 'create-user', 'reset-password', 'validate-mapping'])
    parser.add_argument('--email')
    parser.add_argument('--admin', action='store_true')
    parser.add_argument('--file')
    args = parser.parse_args()
    if args.command == 'validate-mapping':
        from dicom_mapping import load_mapping
        if not args.file:
            parser.error('--file is required')
        print(f'Validated {len(load_mapping(args.file))} active mapping rows')
        return
    import echodata as e
    try:
        e.db.connect(reuse_if_open=True)
        if args.command == 'init-db':
            init_db(e)
            print('Database ready (existing data preserved)')
        else:
            if not args.email:
                parser.error('--email is required')
            password = getpass.getpass('New password (at least 12 characters): ')
            if password != getpass.getpass('Repeat password: '):
                parser.error('Passwords do not match')
            if not 12 <= len(password) <= 1024:
                parser.error('Use a password of 12–1024 characters')
            with e.db.atomic():
                if args.command == 'create-user':
                    create_user(e, args.email, password, args.admin)
                else:
                    user = e.Doctor.get(e.fn.LOWER(e.Doctor.email) == args.email.strip().lower())
                    user.passwordhash = e.hash_password(password)
                    user.save(only=[e.Doctor.passwordhash])
                    e.Session.update(status=False).where(e.Session.whose == user).execute()
            print('User updated')
    finally:
        e.db.close()


if __name__ == '__main__':
    main()
