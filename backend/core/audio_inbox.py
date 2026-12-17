"""Durable Telegram voice-note intake and one unprivileged background worker."""

import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
import uuid
from urllib.parse import quote

import requests

from backend.core import audio_transcription, channels, db, exec_client, paths

cJobPattern = re.compile(r"[a-f0-9]{32}")
cQueueLimit = 20
cJobExpirySeconds = 86400
cMaxTranscriptCharacters = 30000
cMaxWebAudioBytes = 10 * 1024 * 1024
dMimeExtensionAliases = {
  "mpeg": "mp3",
  "mp4": "m4a",
  "wave": "wav",
  "opus": "ogg",
  "oga": "ogg",
}
vWorker = None
vWorkerLock = threading.Lock()


def fMimeToAudioExtension(pMimeType):
  """Deterministic MIME-to-extension mapping that never queries OS mimetypes."""
  vRaw = str(pMimeType or "").split(";", 1)[0].strip().lower()
  if vRaw.count("/") != 1:
    return "bin"
  vType, vSubtype = vRaw.split("/", 1)
  if not re.fullmatch(r"[a-z0-9-]+", vType):
    return "bin"
  vSubtype = vSubtype.split("+", 1)[0]
  if vSubtype.startswith("x-"):
    vSubtype = vSubtype[2:]
  vSubtype = dMimeExtensionAliases.get(vSubtype, vSubtype)
  if re.fullmatch(r"[a-z0-9]{1,8}", vSubtype):
    return vSubtype
  return "bin"


def fEncodePlaybackOgg(pSourcePath, pPlaybackPath, pMaxSeconds):
  """Write a normalized mono Opus copy playable across browsers, or unlink."""
  try:
    vProcess = subprocess.run(
      ["ffmpeg", "-nostdin", "-v", "error", "-y",
       "-protocol_whitelist", "file,pipe",
       "-format_whitelist", "wav,ogg,mp3,mov,matroska,webm,flac,aac,amr,aiff",
       "-i", str(pSourcePath), "-map", "0:a:0", "-vn",
       "-t", str(pMaxSeconds), "-ac", "1",
       "-c:a", "libopus", "-b:a", "32k", str(pPlaybackPath)],
      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
      stderr=subprocess.DEVNULL, timeout=120, check=False
    )
    if vProcess.returncode == 0:
      os.chmod(pPlaybackPath, 0o600)
      return True
    pPlaybackPath.unlink(missing_ok=True)
  except (OSError, subprocess.TimeoutExpired):
    pPlaybackPath.unlink(missing_ok=True)
  return False


def fGetDirectory():
  return Path(paths.fGetBaseDir()) / "audio"


def fGetJobDirectory(pId):
  if not isinstance(pId, str) or not cJobPattern.fullmatch(pId):
    raise ValueError("Invalid audio identifier.")
  return fGetDirectory() / pId


def fReadJob(pId):
  fGetJobDirectory(pId)
  vConnection = db.fOpenAppDb()
  try:
    vRow = vConnection.execute("SELECT * FROM audio_jobs WHERE id = ?", (pId,)).fetchone()
    return dict(vRow) if vRow else None
  finally:
    vConnection.close()


def fGetTelegramAudio(pMessage):
  dAudio = pMessage.get("voice") or pMessage.get("audio")
  if isinstance(dAudio, dict):
    return dAudio
  dDocument = pMessage.get("document")
  if isinstance(dDocument, dict) and str(dDocument.get("mime_type", "")).startswith("audio/"):
    return dDocument
  return None


def fEnqueueTelegram(pMessage, pConfig, pAgentId, pCaption=""):
  dSettings = audio_transcription.fReadSettings()
  audio_transcription.fRequireReady(dSettings)
  dMedia = fGetTelegramAudio(pMessage) or {}
  if not isinstance(dMedia, dict) or not isinstance(dMedia.get("file_id"), str):
    raise audio_transcription.AudioError("Telegram supplied no audio file.")
  if len(dMedia["file_id"]) > 1024 or dMedia.get("file_size", 0) > audio_transcription.cMaxFileBytes:
    raise audio_transcription.AudioError("Telegram audio must be at most 20 MiB.")
  if dMedia.get("duration", 0) > dSettings["max_seconds"]:
    raise audio_transcription.AudioError("Audio exceeds the configured duration limit.")
  vId = uuid.uuid4().hex
  vConnection = db.fOpenAppDb()
  try:
    vConnection.execute("BEGIN IMMEDIATE")
    vExisting = vConnection.execute(
      "SELECT id FROM audio_jobs WHERE source = 'telegram' AND source_chat = ? AND source_message = ?",
      (str(pConfig["chat_id"]), str(pMessage["message_id"]))).fetchone()
    if vExisting:
      return vExisting["id"], False
    vCount = vConnection.execute("SELECT count(*) FROM audio_jobs WHERE state IN ('queued', 'processing', 'transcribed')").fetchone()[0]
    if vCount >= cQueueLimit:
      raise audio_transcription.AudioError("The audio queue is full. Try again after the current notes finish.")
    vConnection.execute(
      "INSERT INTO audio_jobs (id, source, source_chat, source_message, agent_id, turn_id, settings, media, caption, created_at, audience) "
      "VALUES (?, 'telegram', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
      (vId, str(pConfig["chat_id"]), str(pMessage["message_id"]), pAgentId, vId[:16],
       json.dumps(dSettings), json.dumps({"file_id": dMedia["file_id"]}),
       str(pCaption)[:4000], int(time.time()), channels.fAudienceKey("telegram", pConfig)))
    vConnection.commit()
    return vId, True
  finally:
    vConnection.close()


def fUpdateJob(pId, **pFields):
  if not pFields or set(pFields) - {"state", "transcript", "result", "error", "attempts", "retry_at"}:
    raise ValueError("Invalid audio job fields.")
  vConnection = db.fOpenAppDb()
  try:
    vConnection.execute("UPDATE audio_jobs SET " + ", ".join(vKey + " = ?" for vKey in pFields) + " WHERE id = ?",
                         (*pFields.values(), pId))
    vConnection.commit()
  finally:
    vConnection.close()


def fDownloadTelegram(pJob, pConfig):
  vDirectory = fGetJobDirectory(pJob["id"])
  vDirectory.mkdir(parents=True, mode=0o700, exist_ok=True)
  os.chmod(vDirectory, 0o700)
  vPath = vDirectory / "original.audio"
  if vPath.is_file():
    return vPath
  try:
    vResponse = channels.fCallTelegram(pConfig["bot_token"], "getFile", {
      "file_id": json.loads(pJob["media"])["file_id"]})
    try:
      dFile = vResponse.json().get("result", {})
    finally:
      vResponse.close()
    vRemotePath = dFile.get("file_path", "")
    if not re.fullmatch(r"[a-zA-Z0-9_./-]+", vRemotePath) or ".." in vRemotePath or vRemotePath.startswith("/"):
      raise audio_transcription.AudioError("Telegram returned an invalid audio file path.")
    if dFile.get("file_size", 0) > audio_transcription.cMaxFileBytes:
      raise audio_transcription.AudioError("Telegram audio exceeds the 20 MiB download limit.")
    vPartial = vPath.with_suffix(".part")
    vUrl = "https://api.telegram.org/file/bot%s/%s" % (pConfig["bot_token"], quote(vRemotePath, safe="/"))
    vDeadline = time.monotonic() + 180
    with requests.get(vUrl, stream=True, timeout=(15, 30), allow_redirects=False) as vDownload:
      if vDownload.status_code != 200:
        raise audio_transcription.AudioError("Telegram could not download this audio. Send it again.")
      vSize = 0
      with vPartial.open("wb") as vFile:
        os.chmod(vPartial, 0o600)
        for vChunk in vDownload.iter_content(65536):
          vSize += len(vChunk)
          if vSize > audio_transcription.cMaxFileBytes or time.monotonic() > vDeadline:
            raise audio_transcription.AudioError("The audio download exceeded its size or time limit.")
          vFile.write(vChunk)
      if not vSize:
        raise audio_transcription.AudioError("The downloaded audio is empty.")
    os.replace(vPartial, vPath)
    return vPath
  except (requests.RequestException, channels.ChannelError, ValueError, KeyError) as vError:
    if isinstance(vError, audio_transcription.AudioError):
      raise
    raise audio_transcription.AudioError("Could not retrieve the audio from Telegram. Send it again.") from vError


def fSubmitTranscript(pJob):
  # A restart between persisting the text and deleting the original must
  # still honor retention before any saved transcript is submitted.
  vDirectory = fGetJobDirectory(pJob["id"])
  (vDirectory / "original.audio").unlink(missing_ok=True)
  if not json.loads(pJob["settings"])["keep_audio"]:
    (vDirectory / "playback.ogg").unlink(missing_ok=True)
  vText = pJob["transcript"]
  if pJob["caption"]:
    vText = pJob["caption"] + "\n\n" + vText
  if len(vText) > cMaxTranscriptCharacters:
    raise audio_transcription.AudioError("The audio transcript is too long for a chat message.")
  exec_client.fSendChatMessage(pJob["agent_id"], vText, pSource="telegram",
                              pTurnId=pJob["turn_id"], pAudioId=pJob["id"])
  # Queue the answer and finish the job in the same transaction. Retrying
  # after a lost executor response uses the same turn ID, never a second run.
  vConnection = db.fOpenAppDb()
  try:
    vConnection.execute("BEGIN IMMEDIATE")
    vConnection.execute("INSERT OR IGNORE INTO telegram_pending (turn_id, agent_id, reply_to, audience) VALUES (?, ?, ?, ?)",
                         (pJob["turn_id"], pJob["agent_id"], int(pJob["source_message"]), pJob.get("audience", "")))
    vConnection.execute("UPDATE audio_jobs SET state = 'submitted' WHERE id = ?", (pJob["id"],))
    vConnection.commit()
  finally:
    vConnection.close()


def fProcessJob(pJob, pConfig):
  if int(time.time()) - pJob["created_at"] > cJobExpirySeconds:
    raise audio_transcription.AudioError("The audio job expired. Send the note again.")
  if (not pJob.get("audience") or pJob["audience"] != channels.fAudienceKey("telegram", pConfig)):
    raise audio_transcription.AudioError("The Telegram destination changed before this audio was processed.")
  if not pJob["transcript"]:
    # TemporaryDirectory cannot clean itself when the service is killed.
    for vScratch in fGetJobDirectory(pJob["id"]).glob("decode-*"):
      if vScratch.is_dir() and not vScratch.is_symlink():
        shutil.rmtree(vScratch)
    fUpdateJob(pJob["id"], state="processing")
    vPath = fDownloadTelegram(pJob, pConfig)
    dSettings = json.loads(pJob["settings"])
    dResult = audio_transcription.fTranscribe(vPath, dSettings)
    vText = dResult.pop("text")
    fUpdateJob(pJob["id"], state="transcribed", transcript=vText, result=json.dumps(dResult))
    # A normalized Ogg/Opus copy plays consistently in browsers, regardless
    # of whether Telegram received an M4A, MP3 or voice note originally.
    if dSettings["keep_audio"]:
      fEncodePlaybackOgg(vPath, vPath.parent / "playback.ogg", dSettings["max_seconds"])
    vPath.unlink(missing_ok=True)
    pJob = fReadJob(pJob["id"])
  fSubmitTranscript(pJob)


def fSubmitWebAudio(pAgentId, pAudioBytes, pMimeType="", pCaption=""):
  """Transcribe a browser voice recording, keep playback if enabled and start the run."""
  vAgentId = paths.fNormalizeAgentId(pAgentId)
  dSettings = audio_transcription.fReadSettings()
  audio_transcription.fRequireReady(dSettings)
  if not isinstance(pAudioBytes, (bytes, bytearray)) or not (0 < len(pAudioBytes) <= cMaxWebAudioBytes):
    raise audio_transcription.AudioError("Voice recording must be between 1 byte and 10 MiB.")
  vCaption = str(pCaption or "").strip()[:4000]

  dAgentInfo = exec_client.fReadAgentInfo(vAgentId).get("info") or {}
  if not dAgentInfo.get("enabled", True):
    raise audio_transcription.AudioError(
      "Agent %s is disabled. Enable it before talking to it." % (vAgentId,))
  dRunState = exec_client.fReadRunProgress(vAgentId)
  if dRunState.get("pending"):
    raise audio_transcription.AudioError(
      "This agent is still answering the previous message. Wait for it to finish before sending another.")

  vId = uuid.uuid4().hex
  vTurnId = vId[:16]
  vExtension = fMimeToAudioExtension(pMimeType)
  vConnection = db.fOpenAppDb()
  try:
    vConnection.execute("BEGIN IMMEDIATE")
    vCount = vConnection.execute(
      "SELECT count(*) FROM audio_jobs WHERE state IN ('queued', 'processing', 'transcribed')"
    ).fetchone()[0]
    if vCount >= cQueueLimit:
      raise audio_transcription.AudioError(
        "The audio queue is full. Try again after the current notes finish.")
    vConnection.execute(
      "INSERT INTO audio_jobs "
      "(id, source, source_chat, source_message, agent_id, turn_id, settings, media, caption, created_at, state, audience) "
      "VALUES (?, 'web', 'web', ?, ?, ?, ?, ?, ?, ?, 'processing', 'web')",
      (vId, vId, vAgentId, vTurnId, json.dumps(dSettings),
       json.dumps({"mime_type": str(pMimeType or "")[:80]}),
       vCaption, int(time.time()))
    )
    vConnection.commit()
  finally:
    vConnection.close()

  vDirectory = fGetJobDirectory(vId)
  vSourcePath = vDirectory / ("original." + vExtension)
  try:
    vDirectory.mkdir(parents=True, mode=0o700, exist_ok=True)
    os.chmod(vDirectory, 0o700)
    vSourceDescriptor = os.open(
      str(vSourcePath), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(vSourceDescriptor, "wb") as vFile:
      vFile.write(pAudioBytes)

    dResult = audio_transcription.fTranscribe(vSourcePath, dSettings)
    vTranscript = dResult.pop("text")
    vPlaybackPath = vDirectory / "playback.ogg"
    vAudioKept = False
    if dSettings["keep_audio"]:
      vAudioKept = fEncodePlaybackOgg(vSourcePath, vPlaybackPath, dSettings["max_seconds"])
    vSourcePath.unlink(missing_ok=True)

    vMessageText = (vCaption + "\n\n" + vTranscript) if vCaption else vTranscript
    if len(vMessageText) > cMaxTranscriptCharacters:
      raise audio_transcription.AudioError("The audio transcript is too long for a chat message.")

    dSent = exec_client.fSendChatMessage(
      vAgentId, vMessageText, pSource="", pTurnId=vTurnId, pAudioId=vId
    )
    fUpdateJob(vId, state="submitted", transcript=vTranscript, result=json.dumps(dResult))
    if not vAudioKept:
      shutil.rmtree(vDirectory, ignore_errors=True)
    return {
      "agent_id": vAgentId,
      "audio_id": vId,
      "turn_id": dSent.get("turn_id", vTurnId),
      "pid": dSent.get("pid", 0),
      "transcript": vTranscript,
      "audio_available": vAudioKept,
    }
  except Exception:
    shutil.rmtree(vDirectory, ignore_errors=True)
    vCleanConn = db.fOpenAppDb()
    try:
      vCleanConn.execute("DELETE FROM audio_jobs WHERE id = ? AND state != 'submitted'", (vId,))
      vCleanConn.commit()
    finally:
      vCleanConn.close()
    raise


def fRunWorker(pReadConfig, pSay, pLog):
  fGetDirectory().mkdir(mode=0o700, parents=True, exist_ok=True)
  # Services can overlap briefly during a manual restart. Only one process
  # owns decoding and queue recovery; a dead process releases this lock.
  with (fGetDirectory() / "worker.lock").open("a") as vLock:
    fcntl.flock(vLock, fcntl.LOCK_EX)
    vConnection = db.fOpenAppDb()
    try:
      vConnection.execute("UPDATE audio_jobs SET state = 'queued' WHERE source = 'telegram' AND state = 'processing'")
      vConnection.commit()
    finally:
      vConnection.close()
    while True:
      try:
        dConfig = pReadConfig()
        if dConfig:
          fRunOneJob(dConfig, pSay, pLog, pLocked=True)
      except Exception:
        pLog("Audio worker could not process the queue; it will retry.")
      time.sleep(2)


def fRunOneJob(pConfig, pSay, pLog, pLocked=False):
  if not pLocked:
    fGetDirectory().mkdir(mode=0o700, parents=True, exist_ok=True)
    with (fGetDirectory() / "worker.lock").open("a") as vLock:
      try:
        fcntl.flock(vLock, fcntl.LOCK_EX | fcntl.LOCK_NB)
      except BlockingIOError:
        return False
      return fRunOneJob(pConfig, pSay, pLog, pLocked=True)
  vConnection = db.fOpenAppDb()
  try:
    vRow = vConnection.execute("SELECT * FROM audio_jobs WHERE source = 'telegram' AND state IN ('queued', 'transcribed') AND retry_at <= ? ORDER BY created_at, id LIMIT 1",
                               (int(time.time()),)).fetchone()
  finally:
    vConnection.close()
  if not vRow:
    return False
  dJob = dict(vRow)
  try:
    fProcessJob(dJob, pConfig)
  except exec_client.ExecError as vError:
    if ("still answering" in str(vError) or "connect" in str(vError).lower()) and int(time.time()) - dJob["created_at"] < cJobExpirySeconds:
      fUpdateJob(dJob["id"], state="transcribed", retry_at=int(time.time()) + 15)
      return True
    fFailJob(dJob, "The agent could not accept the transcript. Check its configuration.", pConfig, pSay)
  except Exception as vError:
    # AudioError messages are deliberately safe; other exceptions may carry
    # a Telegram URL containing its bot token, so never forward them.
    vReason = str(vError) if isinstance(vError, audio_transcription.AudioError) else "Audio processing failed. Check the server and audio settings."
    fFailJob(dJob, vReason, pConfig, pSay)
  return True


def fFailJob(pJob, pReason, pConfig, pSay):
  from backend.core import telegram_texts
  fUpdateJob(pJob["id"], state="failed", error=pReason)
  shutil.rmtree(fGetJobDirectory(pJob["id"]), ignore_errors=True)
  if pJob.get("audience") and pJob["audience"] == channels.fAudienceKey("telegram", pConfig):
    pSay(pConfig, telegram_texts.fText("audioFailed", None, reason=pReason), int(pJob["source_message"]))


def fStartWorker(pReadConfig, pSay, pLog):
  global vWorker
  with vWorkerLock:
    if vWorker is None or not vWorker.is_alive():
      vWorker = threading.Thread(target=fRunWorker, args=(pReadConfig, pSay, pLog), name="audio-transcription", daemon=True)
      vWorker.start()


def fRemoveAudioIds(pAgentId, plAudioIds):
  lIds = [vId for vId in dict.fromkeys(plAudioIds or [])
          if isinstance(vId, str) and cJobPattern.fullmatch(vId)]
  if not lIds:
    return 0
  vPlaceholders = ", ".join("?" for _ in lIds)
  vConnection = db.fOpenAppDb()
  try:
    lRows = vConnection.execute(
      "SELECT id FROM audio_jobs WHERE agent_id = ? AND state IN ('submitted', 'failed') "
      "AND id IN (" + vPlaceholders + ")",
      (pAgentId, *lIds)
    ).fetchall()
    for vRow in lRows:
      shutil.rmtree(fGetJobDirectory(vRow["id"]), ignore_errors=True)
    if lRows:
      lMatched = [vRow["id"] for vRow in lRows]
      vMatchPlaceholders = ", ".join("?" for _ in lMatched)
      vConnection.execute(
        "DELETE FROM audio_jobs WHERE agent_id = ? AND id IN (" + vMatchPlaceholders + ")",
        (pAgentId, *lMatched)
      )
      vConnection.commit()
    return len(lRows)
  finally:
    vConnection.close()


def fRemoveAgentAudio(pAgentId, pIncludePending=False):
  vConnection = db.fOpenAppDb()
  try:
    vWhere = "agent_id = ?" + ("" if pIncludePending else " AND state IN ('submitted', 'failed')")
    lRows = vConnection.execute("SELECT id FROM audio_jobs WHERE " + vWhere, (pAgentId,)).fetchall()
    for vRow in lRows:
      shutil.rmtree(fGetJobDirectory(vRow["id"]), ignore_errors=True)
    vConnection.execute("DELETE FROM audio_jobs WHERE " + vWhere, (pAgentId,))
    vConnection.commit()
  finally:
    vConnection.close()
