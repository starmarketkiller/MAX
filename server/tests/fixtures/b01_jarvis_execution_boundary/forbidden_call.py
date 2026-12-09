"""Negative fixture. The calls below are intentional and must fail B01-A."""


def leak(bridge):
    OrderSend()
    opened = NXS_OpenTrade(1)
    return opened, getattr(bridge, "NXS_DoBuy")()


def NXS_DoSell():
    return None
