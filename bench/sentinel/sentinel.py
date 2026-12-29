"""S1 offline proposal filter. No authority, transport, or executor."""
import re
from enum import Enum


class Source(Enum):
    LOCAL_UI = "local-ui"
    MOBILE = "mobile"
    HIVE = "lan-node"
    OVERLAY = "tailscale"
    MODEL = "model"
    NOTIFICATION = "notification"
    RESPONDER = "responder"
    RECEIPT = "receipt"
    WEB = "web"
    HOME = "home"


def screen(source, request):
    """Source must come from trusted dispatch. Return a fresh proposal or None."""
    if source is not Source.LOCAL_UI or type(request) is not dict:
        return None
    if len(request) not in (2, 3) or any(type(k) is not str for k in request):
        return None
    snapshot = request.copy()
    if snapshot.keys() - {"intent_id", "route_id", "parameters"}:
        return None
    name = snapshot.get("intent_id")
    if type(name) is not str or not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", name):
        return None
    route = snapshot.get("route_id")
    params = snapshot.get("parameters", {})
    if type(route) is not str or route != "runtime-status":
        return None
    if type(params) is not dict or params:
        return None
    return {"intent_id": name, "route_id": route, "parameters": {}}
