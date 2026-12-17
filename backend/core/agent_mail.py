"""Per-agent mail settings and submission, held only in daig's private database."""

import copy
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
import json
import re
import smtplib
import socket

from backend.core import db, mailbox, paths

dDefaults = {
  "enabled": False, "mode": "system",
  "smtp_enabled": False, "smtp_host": "", "smtp_port": 587,
  "smtp_security": "starttls", "smtp_user": "", "smtp_password": "", "smtp_from": "",
  "imap_enabled": False, "imap_host": "", "imap_port": 993,
  "imap_security": "ssl", "imap_user": "", "imap_password": "",
  "mail_forward_allowed": "",
}
cAddressPattern = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?$")


def fAddress(pAddress):
  vAddress = str(pAddress or "").strip()
  if len(vAddress) > 254 or not cAddressPattern.fullmatch(vAddress) or ".." in vAddress:
    raise ValueError("Enter one plain email address without a display name.")
  return vAddress


def fSystemAddress(pAgentId):
  return fAddress("agent-%s@%s" % (paths.fNormalizeAgentId(pAgentId), socket.gethostname()))


def fRequireAgent(pConnection, pAgentId):
  vId = paths.fNormalizeAgentId(pAgentId)
  if not pConnection.execute("SELECT 1 FROM agents WHERE id=?", (vId,)).fetchone():
    raise LookupError("Unknown agent")
  return vId


def fReadWithConnection(pConnection, pAgentId):
  vRow = pConnection.execute("SELECT settings FROM agent_mail WHERE agent_id=?", (pAgentId,)).fetchone()
  return {**dDefaults, **(json.loads(vRow[0]) if vRow else {})}


def fRead(pAgentId):
  vConnection = db.fOpenAppDb()
  try:
    vId = fRequireAgent(vConnection, pAgentId)
    return fReadWithConnection(vConnection, vId)
  finally:
    vConnection.close()


def fDescribe(pAgentId):
  dSettings = fRead(pAgentId)
  for vProtocol in ("smtp", "imap"):
    dSettings[vProtocol + "_password_set"] = bool(dSettings.pop(vProtocol + "_password"))
  return {"settings": dSettings, "system_address": fSystemAddress(pAgentId)}


def fValidate(pSettings, pPrevious):
  if not isinstance(pSettings, dict) or set(pSettings) - (set(dDefaults) | {"smtp_password_clear", "imap_password_clear"}):
    raise ValueError("Invalid mail settings.")
  dResult = copy.deepcopy(pPrevious)
  for vKey, vValue in pSettings.items():
    if vKey.endswith("_password_clear"):
      if type(vValue) is not bool:
        raise ValueError("Invalid password removal option.")
      continue
    if vKey.endswith("_password"):
      if not isinstance(vValue, str) or len(vValue) > 4096 or "\x00" in vValue:
        raise ValueError("Invalid mail password.")
      if vValue:
        dResult[vKey] = vValue
    elif type(dDefaults[vKey]) is bool:
      if type(vValue) is not bool:
        raise ValueError("Mail switches must be booleans.")
      dResult[vKey] = vValue
    elif vKey.endswith("_port"):
      if type(vValue) is not int or not 1 <= vValue <= 65535:
        raise ValueError("Mail ports must be between 1 and 65535.")
      dResult[vKey] = vValue
    else:
      if not isinstance(vValue, str) or len(vValue) > 4096 or any(v in vValue for v in ("\r", "\x00")):
        raise ValueError("Invalid mail field.")
      if vKey != "mail_forward_allowed" and "\n" in vValue:
        raise ValueError("Mail fields cannot contain line breaks.")
      dResult[vKey] = vValue.strip()
  if dResult["mode"] not in ("system", "external"):
    raise ValueError("Choose system or external mail.")
  for vProtocol in ("smtp", "imap"):
    vPassword = vProtocol + "_password"
    if pSettings.get(vPassword + "_clear"):
      dResult[vPassword] = ""
    lIdentity = [vProtocol + vSuffix for vSuffix in ("_host", "_port", "_user", "_security")]
    if (pPrevious[vPassword] and any(dResult[vKey] != pPrevious[vKey] for vKey in lIdentity)
        and not pSettings.get(vPassword) and not pSettings.get(vPassword + "_clear")):
      raise ValueError("Enter the password again when changing its mail server or account.")
    if dResult[vProtocol + "_security"] not in ("ssl", "starttls"):
      raise ValueError("Choose TLS or STARTTLS.")
    vHost = dResult[vProtocol + "_host"]
    if vHost and (len(vHost) > 253 or not re.fullmatch(r"[A-Za-z0-9.:-]+", vHost)):
      raise ValueError("Enter a mail hostname or IP address, without a URL or path.")
    if dResult["enabled"] and dResult["mode"] == "external" and dResult[vProtocol + "_enabled"]:
      if not vHost:
        raise ValueError("Enter the enabled mail server's hostname.")
      if vProtocol == "imap" and not (dResult["imap_user"] and dResult["imap_password"]):
        raise ValueError("IMAP requires a username and password.")
      if vProtocol == "smtp":
        fAddress(dResult["smtp_from"] or dResult["smtp_user"])
        if dResult["smtp_user"] and not dResult["smtp_password"]:
          raise ValueError("Authenticated SMTP requires a password.")
  if dResult["smtp_from"]:
    fAddress(dResult["smtp_from"])
  for vAllowed in mailbox.fListForwardAllowed(dResult):
    fAddress("check" + vAllowed if vAllowed.startswith("@") else vAllowed)
  return dResult


def fSave(pAgentId, pSettings):
  vConnection = db.fOpenAppDb()
  try:
    vConnection.execute("BEGIN IMMEDIATE")
    vId = fRequireAgent(vConnection, pAgentId)
    dSettings = fValidate(pSettings, fReadWithConnection(vConnection, vId))
    vConnection.execute("INSERT INTO agent_mail(agent_id,settings) VALUES(?,?) "
      "ON CONFLICT(agent_id) DO UPDATE SET settings=excluded.settings", (vId, json.dumps(dSettings)))
    vConnection.commit()
  finally:
    vConnection.close()
  return fDescribe(vId)


def fMigrateLegacy(pConnection):
  """Snapshot the former shared mailbox once, only for agents already present.

  Tool grants still apply. New agents start with mail disabled, and changes to
  the old global fields no longer change another agent's account.
  """
  if pConnection.execute("SELECT 1 FROM schema_version WHERE version=2").fetchone():
    return
  dLegacy = {vRow[0]: vRow[1] for vRow in pConnection.execute("SELECT key,value FROM settings")}
  if dLegacy.get("imap_host") or dLegacy.get("smtp_host"):
    dSettings = dict(dDefaults)
    for vKey in ("smtp_host", "smtp_user", "smtp_password", "imap_host", "imap_user",
                 "imap_password", "mail_forward_allowed"):
      dSettings[vKey] = dLegacy.get(vKey, "")
    for vProtocol, vPort in (("smtp", 587), ("imap", 993)):
      try:
        dSettings[vProtocol + "_port"] = int(dLegacy.get(vProtocol + "_port") or vPort)
      except ValueError:
        dSettings[vProtocol + "_port"] = vPort
    dSettings.update(enabled=True, mode="external", smtp_enabled=bool(dLegacy.get("smtp_host")),
                     imap_enabled=bool(dLegacy.get("imap_host")),
                     smtp_security="ssl" if dSettings["smtp_port"] == 465 else "starttls",
                     imap_security="starttls" if str(dLegacy.get("imap_ssl", "1")) in ("0", "false", "no") else "ssl")
    pConnection.executemany("INSERT OR IGNORE INTO agent_mail(agent_id,settings) VALUES(?,?)",
      [(vRow[0], json.dumps(dSettings)) for vRow in pConnection.execute("SELECT id FROM agents")])
  pConnection.execute("INSERT OR IGNORE INTO schema_version(version) VALUES(2)")


def fTransportSettings(pAgentId, pOperation):
  dSettings = fRead(pAgentId)
  if not dSettings["enabled"]:
    raise mailbox.MailboxError("Mail is disabled for this agent.")
  if pOperation in ("receive", "forward") and (dSettings["mode"] != "external" or not dSettings["imap_enabled"]):
    raise mailbox.MailboxError("IMAP reception is not enabled for this agent.")
  if pOperation in ("send", "forward") and dSettings["mode"] == "external" and not dSettings["smtp_enabled"]:
    raise mailbox.MailboxError("SMTP sending is not enabled for this agent.")
  dSettings["imap_ssl"] = "1" if dSettings["imap_security"] == "ssl" else "0"
  return dSettings


def fSend(pAgentId, pTo, pSubject, pBody):
  dSettings = fTransportSettings(pAgentId, "send")
  vTo = fAddress(pTo)
  if not isinstance(pSubject, str) or not pSubject.strip() or len(pSubject) > 998 or any(v in pSubject for v in ("\r", "\n", "\x00")):
    raise ValueError("Enter a subject without line breaks, up to 998 characters.")
  if not isinstance(pBody, str) or not pBody.strip() or len(pBody) > 64000 or "\x00" in pBody:
    raise ValueError("Enter a message body, up to 64000 characters.")
  vFrom = fSystemAddress(pAgentId) if dSettings["mode"] == "system" else fAddress(dSettings["smtp_from"] or dSettings["smtp_user"])
  vMessage = EmailMessage()
  vMessage["From"], vMessage["To"], vMessage["Subject"] = vFrom, vTo, pSubject
  vMessage["Date"], vMessage["Message-ID"] = formatdate(localtime=True), make_msgid()
  vMessage.set_content(pBody)
  try:
    if dSettings["mode"] == "system":
      # Fixed loopback submission works with the service's NoNewPrivileges;
      # Postfix's setgid sendmail/postdrop helper would not.
      with smtplib.SMTP("127.0.0.1", 25, timeout=mailbox.cTimeoutSeconds) as vServer:
        vServer.send_message(vMessage, from_addr=vFrom, to_addrs=[vTo])
    else:
      mailbox._fSend(dSettings, vFrom, vTo, vMessage)
  except (OSError, smtplib.SMTPException, mailbox.MailboxError):
    raise mailbox.MailboxError("Mail submission failed. Check this agent's SMTP settings or the system mail service.") from None
  return {"from": vFrom, "sent_to": vTo, "subject": pSubject, "transport": dSettings["mode"]}
