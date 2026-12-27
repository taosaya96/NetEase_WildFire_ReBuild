"""Offline development profile. Refuse every external login request."""
# SRC: guis/logon/loginclient.py; called by guis/logon/logonmanager.py.
LOGON_NETEASE_PASSWORD = 1
LOGON_NETEASE_QRCODE = 2
LOGON_OAUTH = 3


class loginClient(object):
    ST_INIT = 'offline'

    def __init__(self, owner):
        self.status = self.ST_INIT
        self.logonType = None
        self.oauthInfo = None

    def init_config(self, *args):
        return False

    def disconnect(self):
        self.status = self.ST_INIT

    def is_qrcode(self):
        return self.logonType == LOGON_NETEASE_QRCODE

    def _unavailable(self, *args, **kwargs):
        raise IOError('No login service is connected to this local project')

    connect_logon = openid_login = qrcode_cancel = _unavailable

