from configparser import ConfigParser

from playerctl_web.syncplay.ini import read_ini_text

def get_syncplay_config():
    # No interpolation: values such as the room name may contain a literal `%`.
    parser = ConfigParser(strict=False, interpolation=None)
    parser.read_string(read_ini_text())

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
