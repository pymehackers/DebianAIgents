"""Tool: mail.send - submit a message using this agent's configured identity."""

from backend.core import agent_api, agent_api_client, tool_registry

cToolName = "mail.send"
cToolDescription = "Send plain-text email from this agent's system or SMTP account. The sender is fixed; SMTP acceptance does not guarantee delivery."
dToolSchema = {
  "type": "object",
  "properties": {
    "to": {"type": "string", "description": "One recipient email address, without a display name."},
    "subject": {"type": "string", "description": "Subject, up to 998 characters, without line breaks."},
    "body": {"type": "string", "description": "Plain-text message body, up to 64000 characters."},
  },
  "required": ["to", "subject", "body"], "additionalProperties": False,
}


def fRunTool(pArguments, pContext):
  try:
    dResult = agent_api_client.fCallFromContext(pContext, agent_api.cVerbMailSend, pArguments)
  except agent_api_client.AgentApiClientError as vError:
    raise tool_registry.ToolFailure("Could not send email: %s" % vError) from None
  return "Message accepted by SMTP from %s to %s." % (dResult["from"], dResult["sent_to"])
