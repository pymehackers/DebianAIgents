"""Authenticated per-agent mail settings; stored passwords are never returned."""

from flask import Blueprint

from backend.core import agent_mail
from backend.web import api, auth

vAgentMailBlueprint = Blueprint("agent_mail", __name__, url_prefix="/api/admin")
vAgentMailBlueprint.before_request(api.fRefuseChangesFromElsewhere)


def fMailResponse(pAction):
  try:
    vResponse, vStatus = api.fSuccess(pAction())
    vResponse.headers["Cache-Control"] = "no-store"
    return vResponse, vStatus
  except LookupError:
    return api.fFailure("Unknown agent", 404)
  except ValueError as vError:
    return api.fFailure(vError, pCode="agentMailInvalid")


@vAgentMailBlueprint.route("/agents/<vAgentId>/mail", methods=["GET"])
@auth.fRequireLogin
def fGetAgentMail(vAgentId):
  return fMailResponse(lambda: agent_mail.fDescribe(vAgentId))


@vAgentMailBlueprint.route("/agents/<vAgentId>/mail", methods=["PUT"])
@auth.fRequireLogin
def fPutAgentMail(vAgentId):
  return fMailResponse(lambda: agent_mail.fSave(vAgentId, api.fGetJsonBody()))
