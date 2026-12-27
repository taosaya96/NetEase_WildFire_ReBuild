"""Offline build of the hot-update interface. Never download or run patches."""
# SRC: helper/clienthotfixhelper.py, account.py, tw2.py
patch_func_hook_run = None
patch_func_hook_tw2_init_enter = None
patch_func_hook_tw2_init_leave = None


def unavailable(*args, **kwargs):
    raise IOError("This build does not support remote hotfixes")


encrypt_client_hotfix = decrypt_client_hotfix = unavailable

