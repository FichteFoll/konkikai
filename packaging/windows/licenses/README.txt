This folder has the licenses of konkikai and of the software in this package.

  konkikai.txt      konkikai itself
  curl              curl.exe, see the README.txt there
  python            Python and the libraries in it
  python-packages   the Python packages konkikai uses
  web-ui            the packages and fonts in the web UI

konkikai uses the library paramiko, which is under the GNU Lesser General
Public License 2.1, see python-packages/paramiko. It is unmodified, and its
source code is in _internal/paramiko. To use konkikai with another version of
paramiko, replace the files there and restart konkikai.

konkikai also uses aniparse, which is under the Mozilla Public License 2.0,
see python-packages/aniparse. It is unmodified, and its source code is in
_internal/aniparse.
