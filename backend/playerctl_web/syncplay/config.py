from configparser import ConfigParser

from playerctl_web.syncplay.ini import config_path

def get_syncplay_config():
    # No interpolation: values such as the room name may contain a literal `%`.
    parser = ConfigParser(strict=False, interpolation=None)
    path = config_path()
    if path.exists():
        with path.open(encoding='utf_8_sig') as fp:
            parser.read_file(fp)

    host = parser.get('server_data', 'host', fallback='syncplay.pl')
    port = parser.get('server_data', 'port', fallback='8999')
    room = parser.get('client_settings', 'room', fallback='default')
    name = parser.get('client_settings', 'name', fallback='Anonymous')

    return {
        "host": host,
        "port": port,
        "room": room,
        "name": name
    }
