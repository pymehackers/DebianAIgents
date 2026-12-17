"""Ephemeral live progress of an active agent run.

Written by runner.py as `agent-xxx` inside its own 0700 home and deleted as
soon as the run finishes. Nothing here is persisted to chat.jsonl: once the
run ends, only the final reply remains in the conversation.

Read by the executor daemon through paths.fReadAgentOwnedFile so symlinks,
FIFOs and oversized files are refused on the open descriptor.
"""

import json
import os
import time

from backend.core import paths

# Leading dot keeps agent_home.py from ever offering this scratch file in an
# agent export package if an export happens mid-run.
cProgressFileName = ".run-progress.json"
cMaxProgressBytes = 64 * 1024
cMaxRecordedCalls = 48
cMaxPreviewCharacters = 240
cMaxStaleSeconds = 900


def fGetProgressPath(pAgentId):
  """Return the path of one agent's ephemeral run-progress file."""
  return os.path.join(paths.fGetAgentHome(pAgentId), cProgressFileName)


def fPreviewText(pValue, pLimit=cMaxPreviewCharacters):
  """Return a compact single-block preview safe to send over SSE."""
  vText = str(pValue or "").strip()
  if len(vText) <= pLimit:
    return vText
  return vText[:pLimit] + "…"


def fPreviewArguments(pdArguments):
  """Format tool call arguments compactly for a live chip."""
  if not pdArguments:
    return "{}"
  try:
    vEncoded = json.dumps(pdArguments, ensure_ascii=False, sort_keys=True)
  except (TypeError, ValueError):
    vEncoded = str(pdArguments)
  return fPreviewText(vEncoded, cMaxPreviewCharacters)


def fWriteProgress(pAgentId, pdState):
  """Atomically write the live progress snapshot as the agent user.

  Never raises: live telemetry must never interrupt the run it describes.
  """
  if not isinstance(pdState, dict):
    return False
  lCalls = list(pdState.get("tool_calls") or [])[-cMaxRecordedCalls:]
  dPayload = {
    "run_id": str(pdState.get("run_id") or "")[:64],
    "turn_id": str(pdState.get("turn_id") or "")[:64],
    "phase": str(pdState.get("phase") or "thinking")[:32],
    "step": max(0, int(pdState.get("step") or 0)),
    "max_steps": max(0, int(pdState.get("max_steps") or 0)),
    "tokens": max(0, int(pdState.get("tokens") or 0)),
    "current_tool": str(pdState.get("current_tool") or "")[:80],
    "tool_calls": [
      {
        "seq": int(dCall.get("seq") or (vIdx + 1)),
        "name": str(dCall.get("name") or "")[:80],
        "arguments": fPreviewText(dCall.get("arguments") or "{}"),
        "result": fPreviewText(dCall.get("result") or ""),
        "failed": bool(dCall.get("failed")),
        "running": bool(dCall.get("running")),
      }
      for vIdx, dCall in enumerate(lCalls)
      if isinstance(dCall, dict)
    ],
    "updated_at": round(time.time(), 3),
  }
  vHome = paths.fGetAgentHome(pAgentId)
  vTempName = "%s.tmp.%d" % (cProgressFileName, os.getpid())
  vHomeFd = None
  try:
    vHomeFd = os.open(vHome, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
      vTempFd = os.open(
        vTempName,
        os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW,
        0o600, dir_fd=vHomeFd
      )
      with os.fdopen(vTempFd, "w", encoding="utf-8") as vFile:
        vFile.write(json.dumps(dPayload, ensure_ascii=False))
      os.replace(vTempName, cProgressFileName, src_dir_fd=vHomeFd, dst_dir_fd=vHomeFd)
      return True
    except OSError:
      try:
        os.unlink(vTempName, dir_fd=vHomeFd)
      except OSError:
        pass
      return False
  except OSError:
    return False
  finally:
    if vHomeFd is not None:
      os.close(vHomeFd)


def fClearProgress(pAgentId):
  """Delete the ephemeral progress file when a run ends."""
  vHomeFd = None
  try:
    vHomeFd = os.open(
      paths.fGetAgentHome(pAgentId),
      os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    )
    os.unlink(cProgressFileName, dir_fd=vHomeFd)
    return True
  except FileNotFoundError:
    return True
  except OSError:
    return False
  finally:
    if vHomeFd is not None:
      os.close(vHomeFd)


def fReadProgress(pAgentId):
  """Read one agent's live progress safely, or return None when idle."""
  try:
    vText, vTruncated = paths.fReadAgentOwnedFile(
      pAgentId, fGetProgressPath(pAgentId), cMaxProgressBytes
    )
  except FileNotFoundError:
    return None
  except OSError:
    return None
  if vTruncated or not vText.strip():
    return None
  try:
    dRaw = json.loads(vText)
  except ValueError:
    return None
  if not isinstance(dRaw, dict):
    return None
  try:
    vUpdatedAt = float(dRaw.get("updated_at") or 0.0)
  except (TypeError, ValueError):
    return None
  if vUpdatedAt <= 0 or (time.time() - vUpdatedAt) > cMaxStaleSeconds:
    return None

  lSanitizedCalls = []
  for vIdx, dCall in enumerate((dRaw.get("tool_calls") or [])[:cMaxRecordedCalls]):
    if not isinstance(dCall, dict):
      continue
    lSanitizedCalls.append({
      "seq": int(dCall.get("seq") or (vIdx + 1)),
      "name": str(dCall.get("name") or "")[:80],
      "arguments": fPreviewText(dCall.get("arguments") or "{}"),
      "result": fPreviewText(dCall.get("result") or ""),
      "failed": bool(dCall.get("failed")),
      "running": bool(dCall.get("running")),
    })

  return {
    "run_id": str(dRaw.get("run_id") or "")[:64],
    "turn_id": str(dRaw.get("turn_id") or "")[:64],
    "phase": str(dRaw.get("phase") or "thinking")[:32],
    "step": max(0, int(dRaw.get("step") or 0)),
    "max_steps": max(0, int(dRaw.get("max_steps") or 0)),
    "tokens": max(0, int(dRaw.get("tokens") or 0)),
    "current_tool": str(dRaw.get("current_tool") or "")[:80],
    "tool_calls": lSanitizedCalls,
  }
