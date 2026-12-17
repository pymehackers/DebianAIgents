"""Read account credit from documented provider APIs, without exposing keys.

DeepSeek: https://api-docs.deepseek.com/api/get-user-balance/
OpenRouter: https://openrouter.ai/docs/api/api-reference/credits/get-remaining-credits
OpenRouter requires permission to read account credits. A key's spending cap
is not account credit and must never be displayed as money available.
"""

import hashlib
import threading
import time
from decimal import Decimal, InvalidOperation

import requests

from backend.core import api_keys

cCacheSeconds = 60
dEndpoints = {
  "deepseek": "https://api.deepseek.com/user/balance",
  "openrouter": "https://openrouter.ai/api/v1/credits",
}
dLocks = {vName: threading.Lock() for vName in dEndpoints}
dCache = {}


def fAmount(pValue):
  """Validate a monetary value without silently turning missing data into zero."""
  vAmount = Decimal(str(pValue))
  if not vAmount.is_finite() or abs(vAmount) > Decimal("1e15"):
    raise ValueError("Invalid balance")
  return vAmount


def fFetchBalance(pProvider, pKey):
  """Query only the provider's fixed HTTPS endpoint; never follow redirects."""
  try:
    with requests.get(dEndpoints[pProvider], headers={
      "Authorization": "Bearer " + pKey,
      "Accept": "application/json",
    }, timeout=(3, 5), allow_redirects=False) as vResponse:
      if vResponse.status_code in (401, 403):
        return {"status": "denied"}
      if vResponse.status_code != 200:
        return {"status": "unavailable"}
      dBody = vResponse.json()
    if pProvider == "deepseek":
      lBalances = []
      for dBalance in dBody["balance_infos"]:
        vCurrency = dBalance["currency"]
        if vCurrency not in ("USD", "CNY"):
          raise ValueError("Unknown currency")
        lBalances.append({"amount": str(fAmount(dBalance["total_balance"])),
                          "currency": vCurrency})
      if not lBalances:
        raise ValueError("Missing balance")
    else:
      dData = dBody["data"]
      vAmount = fAmount(dData["total_credits"]) - fAmount(dData["total_usage"])
      lBalances = [{"amount": str(vAmount), "currency": "USD"}]
    return {"status": "available", "balances": lBalances}
  except (requests.RequestException, ValueError, InvalidOperation,
          KeyError, TypeError, AttributeError):
    # Provider messages and exceptions can contain credentials. Return only
    # our own status, and do not log upstream response bodies or headers.
    return {"status": "unavailable"}


def fGetBalance(pProvider):
  """Return credit for the currently stored shared key, cached for one minute."""
  if pProvider not in dEndpoints:
    return {"status": "unsupported"}
  with dLocks[pProvider]:
    vKey = api_keys.fRead(pProvider)
    if not vKey:
      dCache.pop(pProvider, None)
      return {"status": "missing"}
    vFingerprint = hashlib.sha256(vKey.encode("utf-8")).hexdigest()
    dPrevious = dCache.get(pProvider, {})
    if (dPrevious.get("key") == vFingerprint
        and time.monotonic() < dPrevious.get("expires", 0)):
      return dPrevious["result"]
    dResult = fFetchBalance(pProvider, vKey)
    # A replacement while the request was in flight must not display the
    # previous account's money beside the new key's hint.
    if api_keys.fRead(pProvider) != vKey:
      return {"status": "unavailable"}
    dCache[pProvider] = {"key": vFingerprint, "result": dResult,
                        "expires": time.monotonic() + cCacheSeconds}
    return dResult
