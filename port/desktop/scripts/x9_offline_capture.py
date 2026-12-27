"""This local build has no external recording or upload service."""
def capture_enabled():
    return False


class Unavailable(object):
    def initialize(self):
        return False

    def _unavailable(self, *args, **kwargs):
        raise IOError('External capture is unavailable in the local build')

    save_capture = start_capture = stop_capture = _unavailable
    get_next_upload_id = get_screen_shot = set_screen_shot = recv_data = _unavailable


obs_client = obs_agent = Unavailable()

