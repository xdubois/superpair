"""Type the generated superpair password at the guest greeter after explicit confirmation."""
import re
import subprocess
import time

import libvirt

from .i18n import _
from . import machines, workspace

# Only the generated hex alphabet. The Swiss French and US layouts share these keys.
_KEYS = dict(zip("1234567890abcdef", (*range(2, 12), 30, 48, 46, 32, 18, 33)))
_GREETER = """s=$(loginctl show-seat seat0 -p ActiveSession --value) &&
test -n "$s" &&
test "$(loginctl show-session "$s" -p Class --value)" = greeter &&
test "$(loginctl show-session "$s" -p Active --value)" = yes"""


def at_greeter(name):
    alias = next(k for k, user in workspace.aliases(name).items() if user == "superpair")
    try:
        result = subprocess.run(workspace.ssh(alias, _GREETER, name=name), timeout=8,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def type_password(name, secret):
    """Keep the secret out of external commands, the clipboard and error messages."""
    if not re.fullmatch("[0-9a-f]{20}", secret):
        raise ValueError(_("Only the generated initial password can be typed automatically."))
    try:
        with libvirt.open(workspace.URI) as connection:
            domain = connection.lookupByName(name)
            machines.verify_domain(name, domain.XMLDesc(0))
            if domain.state()[0] != libvirt.VIR_DOMAIN_RUNNING or not at_greeter(name):
                raise RuntimeError(_("The VM must be at the Ubuntu sign-in screen with SSH available."))
            # Do not press Enter. The user remains in control of submitting the form.
            for char in secret:
                domain.sendKey(libvirt.VIR_KEYCODE_SET_LINUX, 20, [_KEYS[char]], 1)
                time.sleep(0.05)
    except libvirt.libvirtError:
        raise RuntimeError(_("Could not type the password. Clear the password field before retrying.")) from None
