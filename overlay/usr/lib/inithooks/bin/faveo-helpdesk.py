#!/usr/bin/python3
"""Set Faveo Helpdesk admin password and email

Option:
    --pass=     unless provided, will ask interactively
    --email=    unless provided, will ask interactively
"""

import sys
import getopt
import bcrypt
import ipaddress
import os
import re
import subprocess
from urllib.parse import urlsplit

from mysqlconf import MySQL
from libinithooks.dialog_wrapper import Dialog
from libinithooks import inithooks_cache


def site_address(value):
    value = value.strip()
    try:
        parsed = urlsplit(value if '://' in value else '//' + value)
        host, port = parsed.hostname, parsed.port
    except ValueError:
        return None
    if (not host or port == 0 or parsed.scheme not in ('', 'https') or
            parsed.username or parsed.password or parsed.path not in ('', '/') or
            parsed.query or parsed.fragment or value.upper() == 'DEFAULT'):
        return None
    host = host.lower().rstrip('.')
    try:
        ip = ipaddress.ip_address(host)
        host = f'[{ip}]' if ip.version == 6 else str(ip)
    except ValueError:
        if len(host) > 253 or not all(re.fullmatch(
                r'(?!-)[a-z0-9-]{1,63}(?<!-)', part) for part in host.split('.')):
            return None
    return host + (f':{port}' if port and port != 443 else '')


def usage(s=None):
    if s:
        print("Error:", s, file=sys.stderr)
    print("Syntax: %s [options]" % sys.argv[0], file=sys.stderr)
    print(__doc__, file=sys.stderr)
    sys.exit(1)


def main():
    try:
        opts, args = getopt.gnu_getopt(sys.argv[1:], "h",
                                       ['help', 'pass=', 'email=', 'domain='])
    except getopt.GetoptError as e:
        usage(e)

    email = ""
    password = ""
    domain = None
    for opt, val in opts:
        if opt in ('-h', '--help'):
            usage()
        elif opt == '--pass':
            password = val
        elif opt == '--email':
            email = val
        elif opt == '--domain':
            domain = val

    action = 'all'
    if os.environ.get('_TURNKEY_RECONFIGURE'):
        d = Dialog('TurnKey Linux - Reconfigure')
        action = d.menu('Faveo settings', 'Choose the setting to change.',
                        [('address', 'Site address'), ('email', 'Administrator email'),
                         ('password', 'Administrator password')])
        if action not in ('address', 'email', 'password'):
            raise RuntimeError('No Faveo setting was selected')
        password = email = ''
        domain = ''

    if action in ('all', 'address') and domain is not None:
        if domain.upper() == 'DEFAULT' and os.environ.get('_TURNKEY_INIT') and sys.stdin.isatty():
            domain = ''
        if not domain:
            if 'd' not in locals():
                d = Dialog('TurnKey Linux - First boot configuration')
            while True:
                value = d.get_input('Faveo site address',
                    'Enter the hostname or IP address people will use to open the site. '
                    'Faveo uses HTTPS. Change this later in Advanced Menu > Reconfigure.',
                    inithooks_cache.read('APP_DOMAIN') or '')
                domain = site_address(value)
                if domain:
                    break
                d.error('Enter a valid hostname or IP address.')
        else:
            domain = site_address(domain)
            if not domain:
                raise ValueError('Invalid Faveo site address')

        url = 'https://' + domain
        env_path = '/var/www/faveo-helpdesk/.env'
        with open(env_path, encoding='utf-8') as source:
            contents = source.read()
        contents, count = re.subn(r'^APP_URL=.*$', lambda _: 'APP_URL=' + url,
                                  contents, flags=re.MULTILINE)
        if count != 1:
            raise RuntimeError('Expected exactly one APP_URL setting')
        with open(env_path, 'w', encoding='utf-8') as target:
            target.write(contents)
        mysql = MySQL()
        mysql.execute('UPDATE faveo.settings_system SET url=%s WHERE id=1;', (url,))
        subprocess.run(['/usr/local/bin/turnkey-artisan', 'config:clear'], check=True)
        inithooks_cache.write('APP_DOMAIN', domain)

    if action in ('all', 'password') and not password:
        d = Dialog('TurnKey Linux - First boot configuration')
        password = d.get_password(
            "Faveo Helpdesk Password",
            "Enter new password for the Faveo Helpdesk 'admin' account.")

    if action in ('all', 'email') and not email:
        if 'd' not in locals():
            d = Dialog('TurnKey Linux - First boot configuration')

        default_email = 'admin@example.com'
        if action == 'email':
            rows = MySQL().execute('SELECT email FROM faveo.users WHERE id=1;', output=True)
            if not rows or not rows[0]['email']:
                raise RuntimeError('Faveo administrator email was not found')
            default_email = rows[0]['email']
        email = d.get_email(
            "Faveo Helpdesk Email",
            "Enter email address for the Faveo Helpdesk 'admin' account.",
            default_email)

    if action in ('all', 'email'):
        inithooks_cache.write('APP_EMAIL', email)
        MySQL().execute('UPDATE faveo.users SET email=%s WHERE id=1;', (email,))
    if action in ('all', 'password'):
        salt = bcrypt.gensalt()
        hashpass = bcrypt.hashpw(password.encode('utf8'), salt).decode('utf8')
        MySQL().execute('UPDATE faveo.users SET password=%s WHERE id=1;', (hashpass,))


if __name__ == "__main__":
    main()
