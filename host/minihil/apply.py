"""Send a validated profile to the device and verify that it took it."""

from itertools import zip_longest

from .config import Plan
from .device import Device, DeviceError
from .protocol import CHANNEL_REASON_NAMES, CHANNEL_TYPE_NAMES, DeviceInfo


class ApplyError(RuntimeError):
    """The device cannot take the profile, refused it or did not store it as sent."""


def apply_plan(device: Device, plan: Plan) -> DeviceInfo:
    """Configure the device and compare what it reads back. Outputs stay passive (CONFIGURED)."""
    info = device.get_info()
    _check_device(info, plan)
    try:
        device.configure(plan.channels)
    except DeviceError as error:
        if error.index is None or error.index >= len(plan.signals):
            raise
        bound = plan.signals[error.index]
        reason = CHANNEL_REASON_NAMES.get(error.reason, f"reason 0x{error.reason:02X}")
        raise ApplyError(f"The device refused {bound.name} ({bound.signal.type} on {bound.signal.pin}): "
                         f"{reason}") from error
    differences = [
        f"{sent.describe() if sent else '(none)'}  <- sent, read back ->  {got.describe() if got else '(none)'}"
        for sent, got in zip_longest(plan.channels, device.get_config()) if sent != got
    ]
    if differences:
        raise ApplyError("The device holds another configuration than sent:\n" + "\n".join(differences))
    return info


def _check_device(info: DeviceInfo, plan: Plan) -> None:
    board = plan.hardware.board
    if info.board_id != board.board_id:
        raise ApplyError(f"The profile is for {board.id} (0x{board.board_id:04X}), the connected board is "
                         f"{info.board_name or 'unknown'} (0x{info.board_id:04X})")
    missing = sorted({channel.type for channel in plan.channels} - set(info.channel_types))
    if missing:
        names = ", ".join(CHANNEL_TYPE_NAMES[channel_type] for channel_type in missing)
        raise ApplyError(f"The firmware does not support {names}: update it")
    if info.max_channels is not None and len(plan.channels) > info.max_channels:
        raise ApplyError(f"The profile has {len(plan.channels)} channels, the device takes {info.max_channels}")
