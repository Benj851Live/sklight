"""SKLight lantern protocol constants (see docs/sklight-protocol.md)."""

DOMAIN = "sklight"
ADV_NAME = "SKLight"


def uuid16(short: str) -> str:
    return f"0000{short}-0000-1000-8000-00805f9b34fb"


CHAR_CMD = uuid16("fff1")
CHAR_NOTIFY = uuid16("fff2")
CHAR_AUTH = uuid16("fff3")
CHAR_TIME = uuid16("fff6")
CHAR_TIMER = uuid16("fff7")

MFG_PASSWORD = 0x3111
MFG_NAME = 0x4360

WHITE_FLOOR = 86
SCENE_COUNT = 9
EFFECT_PREFIX = "Scene "

CMD_RGB = 0x01
CMD_WHITE = 0x02
CMD_POWER = 0x03
CMD_SCENE = 0x04
